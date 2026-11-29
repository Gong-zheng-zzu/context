package api

import (
	"context"
	"errors"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/auth"
	"github.com/contextkeeper/service/internal/engines/bm25"
	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"github.com/contextkeeper/service/internal/memoryledger"
	"github.com/contextkeeper/service/internal/models"
	"github.com/contextkeeper/service/internal/security"
	"github.com/contextkeeper/service/internal/services"
	"github.com/contextkeeper/service/internal/store"
	"github.com/gin-gonic/gin"
)

func (h *Handler) initializeMemoryGovernance() {
	if os.Getenv("MEMORY_GUARD_ENABLED") == "true" {
		base := os.Getenv("OLLAMA_HOST")
		if base == "" {
			base = "http://localhost:11434"
		}
		model := os.Getenv("MEMORY_GUARD_MODEL")
		if model == "" {
			model = "qwen2.5:3b"
		}
		if guard, err := security.NewMemoryGuard(base, model, 2*time.Second); err == nil {
			h.memoryGuard = guard
		} else {
			log.Print("[MemoryGovernance] local model guard unavailable; deterministic fallback")
		}
	}
	// Install the deny gate even when durable initialization fails. A missing
	// key or damaged database may never turn old replicas into approved facts.
	if h.contextService != nil {
		h.contextService.SetMemoryVisibility(func(ctx context.Context, s knowledge.AgentMemoryScope, doc, hash string) bool {
			return h.memoryLedger != nil && h.memoryLedger.Visible(ctx, memoryledger.Scope{TenantID: s.TenantID, WorkspaceID: s.WorkspaceID, UserID: s.UserID, SessionID: s.SessionID}, doc, hash)
		})
	}
	registry, err := security.LoadMemorySourceRegistry(os.Getenv("MEMORY_SOURCE_REGISTRY_FILE"))
	if err != nil {
		log.Print("[MemoryGovernance] source registry unavailable; persistence disabled")
		return
	}
	h.memorySources = registry
	if h.config == nil || strings.TrimSpace(h.config.StoragePath) == "" {
		return
	}
	ledger, err := memoryledger.OpenDirectory(filepath.Join(h.config.StoragePath, "memory-governance"))
	if err != nil {
		log.Print("[MemoryGovernance] encrypted ledger unavailable; persistence disabled")
		return
	}
	h.memoryLedger = ledger
	rows, err := ledger.Approved(context.Background())
	if err != nil {
		_ = ledger.Close()
		h.memoryLedger = nil
		log.Print("[MemoryGovernance] ledger recovery failed; persistence disabled")
		return
	}
	if h.contextService != nil {
		for _, r := range rows {
			h.indexGovernedRecord(r)
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	h.memoryWorkerCancel = cancel
	h.memoryWorkerDone = make(chan struct{})
	go func() {
		defer close(h.memoryWorkerDone)
		ticker := time.NewTicker(15 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				h.retryGovernedWrites(ctx)
				h.retryGovernedDeletes(ctx)
			}
		}
	}()
}

func (h *Handler) retryGovernedDeletes(ctx context.Context) {
	if h.memoryLedger == nil || h.contextService == nil || h.contextService.GetContextService() == nil {
		return
	}
	rows, err := h.memoryLedger.PendingDeletions(ctx)
	if err != nil {
		return
	}
	for _, row := range rows {
		if ctx.Err() != nil {
			return
		}
		executor := &productionSessionDeletionExecutor{resolveSessionStore: func(string) (*store.SessionStore, error) { return h.contextService.SessionStore(), nil }, vectorStore: h.contextService.GetContextService().GetVectorStore(), bm25Index: h.contextService.BM25Index(), auditChain: h.auditChain, capabilities: h.competitionCapabilities, memoryLedger: h.memoryLedger}
		if h.config != nil {
			executor.vectorCollection = h.config.VectorDBCollection
		}
		attempt, cancel := context.WithTimeout(ctx, 15*time.Second)
		result, deleteErr := executor.Delete(attempt, row.UserID, row.SessionID, false)
		cancel()
		if result != nil {
			_ = services.RecordDeletionEvidence(result)
		}
		status := "retry_required"
		if deleteErr == nil && result != nil && result.Complete {
			status = "completed"
		}
		if h.auditChain != nil {
			_, _ = h.auditChain.Append(map[string]interface{}{"stage": "memory_deletion_retry", "status": status, "user_id": row.UserID, "session_id": row.SessionID})
		}
	}
}

func (h *Handler) indexGovernedRecord(r memoryledger.Record) bool {
	if h.contextService == nil {
		return false
	}
	return h.contextService.UpsertBM25Document(bm25.Document{DocID: r.DocID, UserID: r.UserID, TenantID: r.TenantID, WorkspaceID: r.WorkspaceID, SessionID: r.SessionID, Title: r.SourceType, Content: r.Content, Fields: map[string]string{"source_type": r.SourceType}})
}

func governedMetadata(r memoryledger.Record) map[string]interface{} {
	return map[string]interface{}{"tenant_id": r.TenantID, "workspace_id": r.WorkspaceID, "user_id": r.UserID, "session_id": r.SessionID, "doc_id": r.DocID, "source_type": r.SourceType, "source_id": r.SourceID, "trace_id": r.TraceID, "security_decision": r.Decision, "content_sha256": r.ContentHash, "memory_ledger_version": "v1"}
}

// Retry only failed replicas, using the same immutable sanitized version and
// deterministic document IDs. No inbound request metadata is replayed.
func (h *Handler) writeGovernedReplicas(ctx context.Context, r memoryledger.Record) (memoryledger.Record, error) {
	if h.contextService == nil {
		return r, errors.New("memory storage unavailable")
	}
	if r.Replicas == nil {
		r.Replicas = map[string]string{}
	}
	if r.Replicas["vector"] != "success" {
		r.Replicas["vector"] = "failed"
		if _, err := h.contextService.StoreContextDeterministic(ctx, models.StoreContextRequest{SessionID: r.SessionID, UserID: r.UserID, Content: r.Content, Metadata: governedMetadata(r)}); err == nil {
			r.Replicas["vector"] = "success"
		}
	}
	if h.indexGovernedRecord(r) {
		r.Replicas["bm25"] = "success"
	} else {
		r.Replicas["bm25"] = "failed"
	}
	scope := knowledge.AgentMemoryScope{TenantID: r.TenantID, WorkspaceID: r.WorkspaceID, UserID: r.UserID, SessionID: r.SessionID}
	if r.Replicas["graph_2hop"] != "success" {
		r.Replicas["graph_2hop"] = "failed"
		if err := h.contextService.UpsertAgentMemoryGraph(ctx, scope, r.DocID, r.Content); err == nil {
			r.Replicas["graph_2hop"] = "success"
		}
	}
	if r.Replicas["timeline"] != "success" {
		r.Replicas["timeline"] = "failed"
		if err := h.contextService.UpsertAgentMemoryTimeline(ctx, scope, r.DocID, r.Content); err == nil {
			r.Replicas["timeline"] = "success"
		}
	}
	err := h.memoryLedger.FinishWrite(ctx, r.Scope, r.DocID, r.Replicas)
	if err != nil {
		return r, err
	}
	return h.memoryLedger.Get(ctx, r.Scope, r.DocID)
}

func (h *Handler) retryGovernedWrites(ctx context.Context) {
	if h.memoryLedger == nil {
		return
	}
	h.memoryLedger.Lock()
	defer h.memoryLedger.Unlock()
	_ = h.memoryLedger.Expire(ctx)
	pending, err := h.memoryLedger.Pending(ctx, 10)
	if err != nil {
		return
	}
	for _, r := range pending {
		if ctx.Err() != nil {
			return
		}
		if h.auditChain == nil || h.auditChain.ValidateWritable() != nil {
			return
		}
		attempt, cancel := context.WithTimeout(ctx, 15*time.Second)
		updated, e := h.writeGovernedReplicas(attempt, r)
		cancel()
		status := "partial"
		if e == nil {
			status = updated.WriteStatus()
		}
		_, _ = h.auditChain.Append(map[string]interface{}{"stage": "memory_replica_retry", "status": status, "trace_id": r.TraceID, "doc_id": r.DocID, "content_hash": r.ContentHash, "replicas": updated.Replicas})
	}
}

func memoryScope(c *gin.Context, user, session string) memoryledger.Scope {
	tenant := c.GetString("tenant_id")
	workspace := c.GetString("workspace_id")
	if tenant == "" {
		tenant = "tenant-" + user
	}
	if workspace == "" {
		workspace = "workspace-" + user
	}
	return memoryledger.Scope{TenantID: tenant, WorkspaceID: workspace, UserID: user, SessionID: session}
}

func (h *Handler) HandleMemoryQuarantine(c *gin.Context) {
	user, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	if !auth.IsEvaluationRole(c.GetString("role")) && !auth.IsAuditRole(c.GetString("role")) {
		writeCompetitionError(c, 403, "memory_quarantine", "review role required")
		return
	}
	if h.memoryLedger == nil {
		writeCompetitionUnavailable(c, "memory_quarantine", "memory ledger unavailable")
		return
	}
	session := strings.TrimSpace(c.Query("session_id"))
	if session == "" {
		writeCompetitionError(c, 400, "memory_quarantine", "session_id required")
		return
	}
	if h.contextService != nil && h.contextService.SessionStore() != nil {
		if err := verifyExistingSessionOwner(h.contextService.SessionStore(), session, user); err != nil {
			writeCompetitionError(c, 403, "memory_quarantine", "session is not owned by authenticated user")
			return
		}
	}
	records, err := h.memoryLedger.Quarantined(c.Request.Context(), memoryScope(c, user, session))
	if err != nil {
		writeCompetitionUnavailable(c, "memory_quarantine", "quarantine lookup failed")
		return
	}
	// Content is deliberately not serialized. A reviewer can compare the
	// immutable content hash with the separately authorized source submission.
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "records": records, "content_policy": "hash_and_metadata_only", "mode": "live"})
}

func (h *Handler) HandleMemoryReview(c *gin.Context) {
	user, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	if c.GetString("role") != "admin" {
		writeCompetitionError(c, 403, "memory_review", "administrator approval required")
		return
	}
	var req struct {
		SessionID string `json:"session_id"`
		Action    string `json:"action"`
		Confirm   bool   `json:"confirm"`
	}
	if err := c.ShouldBindJSON(&req); err != nil || req.SessionID == "" || !req.Confirm || (req.Action != "approve" && req.Action != "reject") {
		writeCompetitionError(c, 400, "memory_review", "session_id, action approve/reject and confirm=true required")
		return
	}
	if h.memoryLedger == nil || h.auditChain == nil {
		writeCompetitionUnavailable(c, "memory_review", "durable ledger and audit required")
		return
	}
	if h.contextService != nil && h.contextService.SessionStore() != nil {
		if err := verifyExistingSessionOwner(h.contextService.SessionStore(), req.SessionID, user); err != nil {
			writeCompetitionError(c, 403, "memory_review", "session is not owned by authenticated user")
			return
		}
	}
	h.memoryLedger.Lock()
	defer h.memoryLedger.Unlock()
	scope := memoryScope(c, user, req.SessionID)
	original, err := h.memoryLedger.Get(c.Request.Context(), scope, c.Param("doc_id"))
	if err != nil {
		writeCompetitionError(c, 404, "memory_review", "memory not found in authenticated scope")
		return
	}
	if req.Action == "approve" {
		// Human approval cannot waive privacy or deterministic attack rules.
		if h.securityService == nil {
			writeCompetitionUnavailable(c, "memory_review", "security service unavailable")
			return
		}
		normalized := h.securityService.DefendAndNormalizeWithAudit(original.Content)
		safe, _ := security.NewDetector().DetectAndRedact(original.Content)
		if normalized.IsAdversarial || len(security.DetectAgentMemoryThreatsForSource(normalized.NormalizedText, original.SourceType)) > 0 || safe != original.Content {
			writeCompetitionError(c, 409, "memory_review", "content no longer passes immutable safety policy; reject and resubmit sanitized content")
			return
		}
	}
	audit, err := h.auditChain.Append(map[string]interface{}{"stage": "memory_review", "action": req.Action, "reviewer": user, "tenant_id": scope.TenantID, "workspace_id": scope.WorkspaceID, "session_id": scope.SessionID, "doc_id": original.DocID, "content_hash": original.ContentHash, "trace_id": competitionTraceID(c)})
	if err != nil {
		writeCompetitionUnavailable(c, "memory_review", "audit write failed; review was not applied")
		return
	}
	reviewed, err := h.memoryLedger.Review(c.Request.Context(), scope, original.DocID, req.Action == "approve", user)
	if err != nil {
		writeCompetitionError(c, 409, "memory_review", "review state changed or retention expired")
		return
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "record": reviewed, "audit_event_hash": audit, "retry_required": req.Action == "approve", "tool_execution_authorized": false})
}
