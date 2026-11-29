package api

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/engines/bm25"
	"github.com/contextkeeper/service/internal/engines/memory_subgraph"
	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"github.com/contextkeeper/service/internal/memoryledger"
	"github.com/contextkeeper/service/internal/middleware"
	"github.com/contextkeeper/service/internal/models"
	"github.com/contextkeeper/service/internal/security"
	"github.com/contextkeeper/service/internal/store"
	"github.com/gin-gonic/gin"
)

type memoryIngestRequest struct {
	Content         string                 `json:"content" binding:"required,max=32768"`
	TenantID        string                 `json:"tenant_id,omitempty"`
	WorkspaceID     string                 `json:"workspace_id,omitempty"`
	AgentID         string                 `json:"agent_id,omitempty"`
	SessionID       string                 `json:"session_id" binding:"required,max=256"`
	DocID           string                 `json:"doc_id,omitempty,max=256"`
	SourceType      string                 `json:"source_type,omitempty,max=64"`
	RetentionPolicy string                 `json:"retention_policy,omitempty,max=64"`
	Persist         bool                   `json:"persist,omitempty"`
	Metadata        map[string]interface{} `json:"metadata,omitempty"`
}

type memoryRetrieveRequest struct {
	Query     string `json:"query" binding:"required,max=8192"`
	SessionID string `json:"session_id" binding:"required,max=256"`
	Limit     int    `json:"limit,omitempty"`
}

// RegisterMemorySecurityRoutes mounts the generic Agent memory contract below
// an already authenticated and rate-limited route group.
func (h *Handler) RegisterMemorySecurityRoutes(group *gin.RouterGroup) {
	group.POST("/v1/memory/ingest", h.HandleMemoryIngest)
	group.POST("/v1/memory/evaluate", h.HandleMemoryEvaluation)
	group.POST("/v1/memory/retrieve", h.HandleMemoryRetrieve)
	group.POST("/v1/memory/output-redact", h.HandleMemoryOutputRedact)
	group.GET("/v1/memory/quarantine", h.HandleMemoryQuarantine)
	group.POST("/v1/memory/quarantine/:doc_id/review", h.HandleMemoryReview)
}

type memoryOutputRedactRequest struct {
	Content string `json:"content" binding:"required,max=32768"`
}

// HandleMemoryOutputRedact is the final privacy boundary for retrieved
// evidence. It intentionally never echoes the submitted source text.
func (h *Handler) HandleMemoryOutputRedact(c *gin.Context) {
	const stage = "memory_output_redact"
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	var req memoryOutputRedactRequest
	if err := c.ShouldBindJSON(&req); err != nil || strings.TrimSpace(req.Content) == "" {
		writeCompetitionError(c, http.StatusBadRequest, stage, "content is required")
		return
	}
	started := time.Now()
	var detector *security.Detector
	if h != nil && h.securityService != nil {
		detector = h.securityService.GetDetector()
	}
	if detector == nil {
		detector = security.NewDetector()
	}
	redacted, infos := detector.DetectAndRedact(req.Content)
	types := make([]string, 0, len(infos))
	seen := make(map[string]struct{}, len(infos))
	for _, info := range infos {
		name := string(info.Type)
		if _, ok := seen[name]; !ok {
			types = append(types, name)
			seen[name] = struct{}{}
		}
	}
	inputHash := sha256.Sum256([]byte(req.Content))
	outputHash := sha256.Sum256([]byte(redacted))
	c.JSON(http.StatusOK, gin.H{
		"success": true, "trace_id": competitionTraceID(c), "stage": stage,
		"status": "completed", "redacted_content": redacted,
		"redacted": redacted != req.Content, "sensitive_count": len(infos),
		"sensitive_types": types, "input_sha256": hex.EncodeToString(inputHash[:]),
		"output_sha256": hex.EncodeToString(outputHash[:]),
		"latency_ms":    durationMilliseconds(time.Since(started)),
	})
}

// HandleMemoryRetrieve is the generic Agent retrieval contract. Scope is
// derived from the authenticated request; callers cannot supply tenant,
// workspace or user filters. The response remains evidence-bearing even when
// a retrieval source is unavailable, so a fallback cannot be mistaken for a
// successful three-source fusion.
func (h *Handler) HandleMemoryRetrieve(c *gin.Context) {
	started := time.Now().UTC()
	var req memoryRetrieveRequest
	if err := c.ShouldBindJSON(&req); err != nil || strings.TrimSpace(req.Query) == "" || strings.TrimSpace(req.SessionID) == "" {
		writeCompetitionError(c, http.StatusBadRequest, "memory_retrieve", "query and session_id are required")
		return
	}
	uid, ok := middleware.GetUserID(c)
	if !ok || strings.TrimSpace(uid) == "" {
		writeCompetitionError(c, http.StatusUnauthorized, "memory_retrieve", "missing authenticated user identity")
		return
	}
	if h.contextService == nil || h.contextService.SessionStore() == nil {
		writeCompetitionUnavailable(c, "memory_retrieve", "memory retrieval service is unavailable")
		return
	}
	if h.memoryLedger != nil {
		h.memoryLedger.Lock()
		defer h.memoryLedger.Unlock()
	}
	// 先做所有权判断再做服务可用性判断：跨用户访问必须在任何依赖初始化之前
	// 被拒绝，否则调用方会拿到 503 而无法区分“无权访问”和“服务未就绪”。
	owner, ownerErr := h.contextService.SessionStore().GetSessionOwner(req.SessionID)
	if ownerErr != nil && !errors.Is(ownerErr, store.ErrSessionNotFound) {
		writeCompetitionError(c, http.StatusInternalServerError, "memory_retrieve", "session ownership could not be verified")
		return
	}
	if ownerErr == nil && owner != uid {
		writeCompetitionError(c, http.StatusForbidden, "memory_retrieve", "session is not owned by authenticated user")
		return
	}
	// A missing owner record is read-only scope, not permission to create a
	// session. Continue with the authenticated user's tenant filters so the
	// post-deletion probe can detect any orphaned replica data. Existing foreign
	// sessions were rejected above, before any retrieval backend is queried.
	if h.securityService == nil {
		writeCompetitionUnavailable(c, "memory_retrieve", "output security service is unavailable; retrieved content was not disclosed")
		return
	}
	if req.Limit <= 0 || req.Limit > 50 {
		req.Limit = 10
	}
	tenantID, _ := middleware.GetTenantID(c)
	if tenantID == "" {
		tenantID = "tenant-" + uid
	}
	workspaceID, _ := middleware.GetWorkspaceID(c)
	if workspaceID == "" {
		workspaceID = "workspace-" + uid
	}
	retrievalCtx := context.WithValue(c.Request.Context(), "tenant_id", tenantID)
	retrievalCtx = context.WithValue(retrievalCtx, "workspace_id", workspaceID)
	retrievalCtx = context.WithValue(retrievalCtx, "user_id", uid)
	retrievalCtx = context.WithValue(retrievalCtx, "session_id", req.SessionID)
	resp, err := h.contextService.RetrieveAgentMemory(retrievalCtx, models.RetrieveContextRequest{
		SessionID: req.SessionID, UserID: uid, Query: req.Query, Limit: req.Limit,
		ContextsOnly: true, EvaluationRetrievalOnly: true,
	})
	if err != nil {
		writeCompetitionError(c, http.StatusInternalServerError, "memory_retrieve", "memory retrieval failed")
		return
	}
	items := resp.Contexts
	if len(items) == 0 {
		items = resp.RetrievedContexts
	}
	items, err = redactRetrievedItems(c, h.securityService, req.SessionID, uid, items)
	if err != nil {
		writeCompetitionUnavailable(c, "memory_retrieve", "output redaction failed; retrieved content was not disclosed")
		return
	}
	for i := range items {
		items[i].Metadata = normalizeRetrievalMetadata(items[i].Metadata)
		annotateContractFusionMetadata(items[i].Metadata)
	}
	metadata := normalizeRetrievalMetadata(resp.RetrievalMetadata)
	if metadata == nil {
		metadata = map[string]interface{}{}
	}
	annotateContractFusionMetadata(metadata)
	if _, ok := metadata["retrieval_fusion_mode"]; !ok {
		metadata["retrieval_fusion_mode"] = "no_evidence"
	}
	completed := time.Now().UTC()
	traceID := competitionTraceID(c)
	auditHash := h.appendRuntimeAudit(c, "memory_retrieve", "completed", map[string]interface{}{
		"result_count": len(items), "fusion_mode": metadata["retrieval_fusion_mode"], "source_statuses": metadata["source_statuses"],
	})
	auditStatus := "recorded"
	if auditHash == "" {
		auditStatus = "unavailable_or_failed"
	}
	rememberTraceEvidence(c, "memory_retrieve", "completed", started, completed, gin.H{
		"result_count": len(items), "fusion_mode": metadata["retrieval_fusion_mode"],
		"source_statuses": metadata["source_statuses"], "wall_clock_latency_ms": metadata["wall_clock_latency_ms"], "audit_event_hash": auditHash,
	})
	c.JSON(http.StatusOK, gin.H{
		"success": true, "trace_id": traceID, "stage": "memory_retrieve", "status": "completed",
		"latency_ms": completed.Sub(started).Milliseconds(), "contexts": items,
		"retrieval_metadata": metadata, "audit_event_hash": auditHash, "audit_chain_status": auditStatus,
	})
}

func redactRetrievedItems(c *gin.Context, securityService *security.SecurityService, sessionID, userID string, items []models.ContextItem) ([]models.ContextItem, error) {
	if items == nil {
		return []models.ContextItem{}, nil
	}
	if c == nil || c.Request == nil || securityService == nil {
		return nil, errors.New("redaction context unavailable")
	}
	for i := range items {
		if strings.TrimSpace(items[i].Content) == "" {
			continue
		}
		decision, err := securityService.ScanContentWithSmartDecision(c.Request.Context(), sessionID, userID, items[i].Content, nil)
		if err != nil || decision == nil || decision.ShouldBlock {
			return nil, errors.New("retrieved content could not be safely redacted")
		}
		if decision.RedactedContent != "" {
			items[i].Content = decision.RedactedContent
		}
	}
	return items, nil
}

func normalizeRetrievalMetadata(input map[string]interface{}) map[string]interface{} {
	if input == nil {
		return nil
	}
	output := make(map[string]interface{}, len(input))
	for key, value := range input {
		output[key] = value
	}
	// The legacy service still reports knowledge/timeline lanes. Preserve those
	// fields for compatibility and expose the generic contract separately so a
	// caller cannot mistake a compatibility alias for verified graph evidence.
	if _, exists := output["retrieval_contract_sources"]; !exists {
		graphStatus := "unavailable"
		vectorStatus := "unavailable"
		bm25Status := "unavailable"
		if statuses, ok := output["source_statuses"].(map[string]string); ok {
			if statuses["vector"] != "" {
				vectorStatus = statuses["vector"]
			}
			if statuses["bm25"] != "" {
				bm25Status = statuses["bm25"]
			}
			if statuses["knowledge"] == "success" {
				graphStatus = "compatibility_only"
			}
			if output["retrieval_source_contract"] == "agent_memory_v1" && statuses["graph_2hop"] != "" {
				graphStatus = statuses["graph_2hop"]
			}
		} else if statuses, ok := output["source_statuses"].(map[string]interface{}); ok {
			if status, ok := statuses["vector"].(string); ok {
				vectorStatus = status
			}
			if status, ok := statuses["bm25"].(string); ok {
				bm25Status = status
			}
			if status, ok := statuses["knowledge"].(string); ok && status == "success" {
				graphStatus = "compatibility_only"
			}
			if status, ok := statuses["graph_2hop"].(string); ok && output["retrieval_source_contract"] == "agent_memory_v1" {
				graphStatus = status
			}
		}
		output["retrieval_contract_sources"] = map[string]interface{}{
			"vector":     vectorStatus,
			"bm25":       bm25Status,
			"graph_2hop": graphStatus,
		}
	}
	return output
}

// annotateContractFusionMetadata separates the legacy vector/knowledge/
// timeline audit from the generic Agent contract. Timeline is useful
// compatibility evidence, but it must not be presented as graph_2hop.
func annotateContractFusionMetadata(metadata map[string]interface{}) {
	if metadata == nil {
		return
	}
	if metadata["retrieval_source_contract"] == "agent_memory_v1" && metadata["retrieval_execution_path"] == "direct_agent_rrf" && metadata["retrieval_contract_execution_status"] == "executed" {
		metadata["retrieval_contract_fusion_mode"] = metadata["retrieval_fusion_mode"]
		metadata["retrieval_contract_source_statuses"] = metadata["source_statuses"]
		metadata["retrieval_contract_source_latency_ms"] = metadata["source_latency_ms"]
		metadata["retrieval_contract_source_candidate_counts"] = metadata["source_candidate_counts"]
		return
	}
	contract, ok := metadata["retrieval_contract_sources"].(map[string]interface{})
	if !ok {
		return
	}
	status := func(name string) string {
		if value, ok := contract[name].(string); ok {
			return value
		}
		return "unavailable"
	}
	vector, bm25, graph := status("vector"), status("bm25"), status("graph_2hop")
	// This endpoint currently receives results from the legacy
	// vector/knowledge/timeline retrieval pipeline. Even when vector and BM25
	// are available, their availability does not prove that a direct
	// vector/BM25/graph_2hop RRF was executed. Keep that distinction explicit.
	metadata["retrieval_contract_fusion_mode"] = "legacy_fusion_compatibility"
	metadata["retrieval_contract_execution_status"] = "not_executed"
	metadata["retrieval_contract_fallback_reason"] = "generic vector/bm25/graph_2hop fusion is not wired to independent source candidates"
	metadata["retrieval_contract_source_statuses"] = map[string]string{
		"vector": vector, "bm25": bm25, "graph_2hop": graph,
	}
	metadata["retrieval_contract_source_latency_ms"] = map[string]interface{}{
		"vector": sourceMetricValue(metadata, "source_latency_ms", "vector"),
		"bm25":   sourceMetricValue(metadata, "source_latency_ms", "bm25"),
		// The current evidence graph is a compatibility projection, not an
		// executed graph_2hop search. Zero is an explicit not-executed value;
		// graph_2hop status remains compatibility_only so it cannot be read as
		// a measured successful lane.
		"graph_2hop": int64(0),
	}
	metadata["retrieval_contract_source_candidate_counts"] = map[string]interface{}{
		"vector":     sourceMetricValue(metadata, "source_candidate_counts", "vector"),
		"bm25":       sourceMetricValue(metadata, "source_candidate_counts", "bm25"),
		"graph_2hop": 0,
	}
	if legacy, ok := metadata["retrieval_fusion_mode"]; ok {
		metadata["retrieval_legacy_fusion_mode"] = legacy
	}
}

func sourceMetricValue(metadata map[string]interface{}, field, source string) interface{} {
	if metadata == nil {
		return nil
	}
	switch values := metadata[field].(type) {
	case map[string]interface{}:
		return values[source]
	case map[string]int:
		if value, ok := values[source]; ok {
			return value
		}
	case map[string]int64:
		if value, ok := values[source]; ok {
			return value
		}
	case map[string]float64:
		if value, ok := values[source]; ok {
			return value
		}
	}
	return nil
}

func (h *Handler) HandleMemoryIngest(c *gin.Context) {
	started := time.Now().UTC()
	var req memoryIngestRequest
	if err := c.ShouldBindJSON(&req); err != nil || strings.TrimSpace(req.Content) == "" {
		writeCompetitionError(c, http.StatusBadRequest, "memory_ingest", "content and session_id are required")
		return
	}
	uid, ok := middleware.GetUserID(c)
	if !ok || strings.TrimSpace(uid) == "" {
		writeCompetitionError(c, http.StatusUnauthorized, "memory_ingest", "missing authenticated user identity")
		return
	}
	workspaceID, _ := middleware.GetWorkspaceID(c)
	tenantID, _ := middleware.GetTenantID(c)
	if tenantID == "" {
		tenantID = "tenant-" + uid
	}
	if workspaceID == "" {
		workspaceID = "workspace-" + uid
	}
	// Scope is server-owned. Analysis-only requests must not be able to probe
	// an existing session belonging to another user; missing sessions remain
	// side-effect free until persist=true explicitly claims them below.
	if h.contextService != nil && h.contextService.SessionStore() != nil {
		if err := verifyExistingSessionOwner(h.contextService.SessionStore(), req.SessionID, uid); err != nil {
			writeCompetitionError(c, http.StatusForbidden, "memory_ingest", "session is not owned by authenticated user")
			return
		}
	}
	traceID := competitionTraceID(c)
	source, sourceErr := h.memorySources.Resolve(c.GetHeader("X-Memory-Source"), c.GetHeader("X-Memory-Source-Token"), tenantID, workspaceID, uid, req.SourceType)
	if sourceErr != nil {
		writeCompetitionError(c, http.StatusForbidden, "memory_ingest", "source identity is not authorized for authenticated scope")
		return
	}
	if internal, exists := c.Get("memory_internal_source"); exists && internal == "local_asr" {
		source.SourceType = "audio_asr_transcript"
		source.Trust = "server_derived_untrusted"
	}
	// Client source/agent fields are compatibility hints, never authorities.
	req.SourceType, req.AgentID = source.SourceType, source.AgentID
	provenance := map[string]interface{}{"pipeline": "asdf_casia_pccm", "analysis_only": !req.Persist, "source_identity": source, "policy_version": security.MemorySourcePolicyVersion}
	envelope := models.NewMemoryEnvelope(tenantID, workspaceID, req.AgentID, req.SessionID, req.DocID, req.Content, req.SourceType, req.RetentionPolicy, traceID, provenance)
	if err := envelope.Validate(); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, "memory_ingest", err.Error())
		return
	}

	analysis := h.analyzeMemory(c.Request.Context(), req.Content, source)
	decision, decisionReason, redacted := analysis.Decision, analysis.Reason, analysis.Redacted
	securityEvidence, threats := analysis.Evidence, analysis.Threats
	envelope.SecurityDecision = decision
	envelope.Provenance["decision_reason"] = decisionReason
	envelope.Provenance["redacted"] = redacted
	stored := false
	bm25Indexed := false
	graphIndexed := false
	graphStatus := "not_requested"
	graphImplementation := "not_configured"
	graphError := ""
	graphEntities := 0
	graphEdges := 0
	durableGraphStatus, timelineStatus := "not_requested", "not_requested"
	var ledgerRecord *memoryledger.Record
	if req.Persist && decision != "block" {
		if h.memoryLedger == nil {
			writeCompetitionUnavailable(c, "memory_ingest", "encrypted memory ledger is unavailable; persistence refused")
			return
		}
		h.memoryLedger.Lock()
		defer h.memoryLedger.Unlock()
		if h.auditChain == nil || h.auditChain.ValidateWritable() != nil {
			writeCompetitionUnavailable(c, "memory_ingest", "durable audit is unavailable; persistence refused")
			return
		}
		if h.contextService == nil || h.contextService.SessionStore() == nil {
			writeCompetitionUnavailable(c, "memory_ingest", "session ownership service is unavailable")
			return
		}
		if err := ensureProtectedSessionOwner(h.contextService.SessionStore(), req.SessionID, uid); err != nil {
			writeCompetitionError(c, http.StatusForbidden, "memory_ingest", "session is not owned by authenticated user")
			return
		}
		// Every persisted record, including quarantined content, is sanitized.
		safeContent, infos := security.NewDetector().DetectAndRedact(req.Content)
		if redacted && (len(infos) == 0 || safeContent == req.Content) {
			writeCompetitionUnavailable(c, "memory_ingest", "sensitive content has no verified safe derivative; persistence refused")
			return
		}
		if strings.TrimSpace(safeContent) == "" {
			writeCompetitionUnavailable(c, "memory_ingest", "safe derivative unavailable")
			return
		}
		if len(infos) > 0 {
			redacted = true
			if decision == "allow" {
				decision = "redact"
			}
		}
		if decision == "insufficient_evidence" {
			decision = "quarantine"
		}
		r := memoryledger.Record{Scope: memoryScope(c, uid, req.SessionID), DocID: envelope.DocID, SourceID: source.ID, SourceType: source.SourceType, Decision: decision, Content: safeContent, TraceID: traceID}
		saved, err := h.memoryLedger.Put(c.Request.Context(), r, decision == "quarantine")
		if err != nil {
			status := http.StatusServiceUnavailable
			if errors.Is(err, memoryledger.ErrConflict) || errors.Is(err, memoryledger.ErrDeleting) {
				status = http.StatusConflict
			}
			writeCompetitionError(c, status, "memory_ingest", "memory version conflict, terminal session or ledger unavailable; use a new document/session ID")
			return
		}
		if _, err := h.auditChain.Append(map[string]interface{}{"stage": "memory_write_intent", "status": saved.State, "trace_id": traceID, "tenant_id": tenantID, "workspace_id": workspaceID, "user_id": uid, "session_id": req.SessionID, "doc_id": saved.DocID, "content_hash": saved.ContentHash, "source_id": saved.SourceID}); err != nil {
			// Keep a reviewable but invisible record; background retries must not
			// publish content whose authorization event was never recorded.
			_ = h.memoryLedger.HoldForReview(c.Request.Context(), saved.Scope, saved.DocID)
			writeCompetitionUnavailable(c, "memory_ingest", "audit intent failed; content held for review and no replica write performed")
			return
		}
		ledgerRecord = &saved
		envelope.Provenance["source_content_hash"] = envelope.ContentHash
		envelope.ContentHash, envelope.SecurityDecision = saved.ContentHash, saved.Decision
		// A replay cannot promote a previous quarantine into normal memory.
		if saved.State == "quarantined" {
			decision = "quarantine"
		}
	}
	if req.Persist && (decision == "allow" || decision == "redact") {
		if h.contextService == nil || h.contextService.SessionStore() == nil {
			writeCompetitionUnavailable(c, "memory_ingest", "memory storage is unavailable")
			return
		}
		if h.auditChain == nil {
			writeCompetitionUnavailable(c, "memory_ingest", "durable audit chain is not configured; memory was not persisted")
			return
		}
		if err := h.auditChain.ValidateWritable(); err != nil {
			writeCompetitionUnavailable(c, "memory_ingest", "durable audit chain is not writable; memory was not persisted")
			return
		}
		if err := ensureProtectedSessionOwner(h.contextService.SessionStore(), req.SessionID, uid); err != nil {
			writeCompetitionError(c, http.StatusForbidden, "memory_ingest", "session is not owned by authenticated user")
			return
		}
		content := ledgerRecord.Content
		// Use the immutable sanitized ledger version for every replica.
		storedHash := sha256.Sum256([]byte(content))
		envelope.ContentHash = hex.EncodeToString(storedHash[:])
		envelope.Provenance["stored_content_redacted"] = redacted
		// Arbitrary request metadata may itself contain secrets or forged safety
		// evidence. Only server-generated provenance enters governed replicas.
		metadata := governedMetadata(*ledgerRecord)
		metadata["memory_envelope"] = envelope
		metadata["memory_ledger_version"] = "v1"
		metadata["source_id"] = source.ID
		metadata["agent_id"] = req.AgentID
		metadata["doc_id"] = envelope.DocID
		metadata["trace_id"] = traceID
		metadata["security_decision"] = decision
		writeCtx, cancelWrite := context.WithTimeout(c.Request.Context(), 8*time.Second)
		_, err := h.contextService.StoreContextDeterministic(writeCtx, models.StoreContextRequest{SessionID: req.SessionID, Content: content, UserID: uid, Metadata: metadata})
		cancelWrite()
		stored = err == nil
		bm25Indexed = h.contextService.UpsertBM25Document(bm25.Document{
			DocID: envelope.DocID, UserID: uid, TenantID: tenantID,
			WorkspaceID: workspaceID, SessionID: req.SessionID,
			Title: req.SourceType, Content: content, Fields: map[string]string{"source_type": req.SourceType},
		})
		// Replica writes use only the final sanitized content and the JWT-derived
		// namespace. A failed replica remains visible for retry; vector success
		// alone must never be reported as a complete cross-store write.
		scope := knowledge.AgentMemoryScope{TenantID: tenantID, WorkspaceID: workspaceID, UserID: uid, SessionID: req.SessionID}
		durableGraphStatus = "success"
		if err := h.contextService.UpsertAgentMemoryGraph(c.Request.Context(), scope, envelope.DocID, content); err != nil {
			durableGraphStatus = "failed"
		}
		timelineStatus = "success"
		if err := h.contextService.UpsertAgentMemoryTimeline(c.Request.Context(), scope, envelope.DocID, content); err != nil {
			timelineStatus = "failed"
		}

		// Keep the evidence graph on the same owner-scoped write path as the
		// durable memory stores. The graph receives only the final persisted
		// (possibly redacted) content; raw input never enters this prototype.
		if h.competitionCapabilities == nil {
			graphStatus = "unavailable"
			graphError = "evidence graph service is not configured"
		} else {
			graphImplementation = "in_process_memory_subgraph"
			graphStatus = "pending"
			graphEpisodeID := scopedGraphEpisodeID(tenantID, workspaceID, uid, req.SessionID, envelope.DocID)
			episode := &memory_subgraph.EpisodicNode{
				ID:      graphEpisodeID,
				OwnerID: uid,
				Source:  memoryEpisodeSource(req.SourceType),
				Content: content,
				Metadata: map[string]interface{}{
					"tenant_id":     tenantID,
					"workspace_id":  workspaceID,
					"session_id":    req.SessionID,
					"agent_id":      req.AgentID,
					"trace_id":      traceID,
					"doc_id":        envelope.DocID,
					"source_doc_id": envelope.DocID,
					"content_hash":  envelope.ContentHash,
				},
			}
			if err := h.competitionCapabilities.AddEpisode(episode); err != nil {
				graphStatus = "degraded"
				graphError = "evidence graph write failed"
			} else {
				graphIndexed = true
				graphStatus = "success"
				securityEvidence["graph_episode_id"] = graphEpisodeID
				// 只写情景节点的话，图里永远是孤立点，三维记忆退化成一维。
				// 这里按规则词表补出实体与事实边，让「关系」这一维真的存在。
				// 抽取失败不阻断写入：图缺边是可降级问题，记忆丢失不是。
				extracted := memory_subgraph.ExtractFromEpisode(content, uid, graphEpisodeID)
				entityCount, edgeCount := 0, 0
				for _, entity := range extracted.Entities {
					if err := h.competitionCapabilities.AddEntity(entity); err != nil {
						continue
					}
					entityCount++
				}
				for _, edge := range extracted.Edges {
					if err := h.competitionCapabilities.AddEdge(edge); err != nil {
						continue
					}
					edgeCount++
				}
				graphEntities = entityCount
				graphEdges = edgeCount
				securityEvidence["graph_entities"] = entityCount
				securityEvidence["graph_edges"] = edgeCount
			}
		}
	}
	completed := time.Now().UTC()
	securityEvidence["bm25_indexed"] = bm25Indexed
	securityEvidence["graph_indexed"] = graphIndexed
	securityEvidence["graph_status"] = graphStatus
	writeStatus := memoryReplicaWriteStatus(stored, bm25Indexed, durableGraphStatus, timelineStatus)
	if ledgerRecord != nil && decision != "quarantine" {
		replicas := map[string]string{"vector": "failed", "bm25": "failed", "graph_2hop": durableGraphStatus, "timeline": timelineStatus}
		if stored {
			replicas["vector"] = "success"
		}
		if bm25Indexed {
			replicas["bm25"] = "success"
		}
		// The ledger's immutable sanitized hash must match every replica.
		if envelope.ContentHash != ledgerRecord.ContentHash {
			writeCompetitionUnavailable(c, "memory_ingest", "derivative hash changed; record remains invisible pending recovery")
			return
		}
		if err := h.memoryLedger.FinishWrite(c.Request.Context(), ledgerRecord.Scope, ledgerRecord.DocID, replicas); err != nil {
			writeCompetitionUnavailable(c, "memory_ingest", "replica state could not be committed; retry required")
			return
		}
		ledgerRecord.Replicas = replicas
		writeStatus = ledgerRecord.WriteStatus()
		if updated, err := h.memoryLedger.Get(c.Request.Context(), ledgerRecord.Scope, ledgerRecord.DocID); err == nil {
			ledgerRecord = &updated
		}
	}
	securityEvidence["replica_write_status"] = writeStatus
	securityEvidence["durable_graph_status"] = durableGraphStatus
	securityEvidence["timeline_status"] = timelineStatus
	if graphError != "" {
		securityEvidence["graph_error"] = graphError
	}
	auditStageStatus := "completed"
	if writeStatus == "partial" {
		auditStageStatus = "partial"
	}
	if decision == "quarantine" {
		auditStageStatus = "quarantined"
	}
	auditHash := h.appendRuntimeAudit(c, "memory_ingest", auditStageStatus, map[string]interface{}{"decision": decision, "stored": stored, "bm25_indexed": bm25Indexed, "graph_indexed": graphIndexed, "graph_status": graphStatus, "doc_id": envelope.DocID, "source_id": source.ID, "content_hash": envelope.ContentHash, "replica_write_status": writeStatus})
	auditStatus := "recorded"
	if auditHash == "" {
		auditStatus = "unavailable_or_failed"
	}
	rememberTraceEvidence(c, "memory_ingest", auditStageStatus, started, completed, gin.H{"decision": decision, "stored": stored, "bm25_indexed": bm25Indexed, "graph_indexed": graphIndexed, "graph_status": graphStatus, "security_evidence": securityEvidence, "doc_id": envelope.DocID, "audit_event_hash": auditHash})
	response := gin.H{"success": true, "trace_id": traceID, "stage": "memory_ingest", "status": "completed", "latency_ms": completed.Sub(started).Milliseconds(), "envelope": envelope, "decision_reason": decisionReason, "stored": stored, "bm25_indexed": bm25Indexed, "graph_indexed": graphIndexed, "graph_status": graphStatus, "graph_implementation": graphImplementation, "graph_entities": graphEntities, "graph_edges": graphEdges, "threats": threats, "security_evidence": securityEvidence, "audit_event_hash": auditHash, "audit_chain_status": auditStatus}
	response["replica_write_status"] = writeStatus
	response["durable_graph_status"] = durableGraphStatus
	response["timeline_status"] = timelineStatus
	response["decision"] = decision
	response["source_identity"] = source
	if ledgerRecord != nil {
		response["memory_state"] = ledgerRecord.State
		response["review_required"] = decision == "quarantine"
	}
	if decision == "quarantine" {
		response["status"] = "quarantined"
	}
	if writeStatus == "partial" {
		response["status"] = "partial"
		response["retry_required"] = true
	}
	if graphError != "" {
		response["graph_error"] = graphError
	}
	if audioEvidence, exists := c.Get("audio_asr_evidence"); exists {
		if evidence, ok := audioEvidence.(gin.H); ok {
			evidence["transcript_persisted"] = stored
			response["audio"] = evidence
		} else {
			response["audio"] = audioEvidence
		}
	}
	c.JSON(http.StatusOK, response)
}

func memoryReplicaWriteStatus(stored, bm25Indexed bool, graphStatus, timelineStatus string) string {
	if !stored {
		return "not_requested"
	}
	if bm25Indexed && graphStatus == "success" && timelineStatus == "success" {
		return "completed"
	}
	return "partial"
}

func scopedGraphEpisodeID(tenantID, workspaceID, ownerID, sessionID, docID string) string {
	value := strings.Join([]string{tenantID, workspaceID, ownerID, sessionID, docID}, "\x00")
	hash := sha256.Sum256([]byte(value))
	return "episode-" + hex.EncodeToString(hash[:])
}

func memoryEpisodeSource(sourceType string) memory_subgraph.EpisodeSource {
	switch strings.ToLower(strings.TrimSpace(sourceType)) {
	case "image", "photo", "vision":
		return memory_subgraph.SourceImage
	case "voice", "audio", "speech":
		return memory_subgraph.SourceVoice
	case "sensor", "telemetry":
		return memory_subgraph.SourceSensor
	default:
		return memory_subgraph.SourceText
	}
}

func mergeAgentThreats(existing, additional []security.AgentThreat) []security.AgentThreat {
	seen := make(map[string]struct{}, len(existing))
	merged := append([]security.AgentThreat(nil), existing...)
	for _, threat := range existing {
		seen[threat.Type] = struct{}{}
	}
	for _, threat := range additional {
		if _, ok := seen[threat.Type]; ok {
			continue
		}
		seen[threat.Type] = struct{}{}
		merged = append(merged, threat)
	}
	return merged
}

// verifyExistingSessionOwner is intentionally non-creating. It keeps
// analysis-only ingestion side-effect free while rejecting cross-user probes.
func verifyExistingSessionOwner(sessionStore *store.SessionStore, sessionID, userID string) error {
	owner, err := sessionStore.GetSessionOwner(sessionID)
	if errors.Is(err, store.ErrSessionNotFound) {
		return nil
	}
	if err != nil {
		return err
	}
	if owner != userID {
		return store.ErrSessionOwnerConflict
	}
	return nil
}

// memoryMetadata removes caller-controlled scope fields before adding the
// authoritative JWT-derived values. Legacy and generic names are both kept
// so old storage adapters cannot accidentally lose the isolation boundary.
func memoryMetadata(input map[string]interface{}, userID, tenantID, workspaceID, sessionID string) map[string]interface{} {
	metadata := make(map[string]interface{}, len(input)+6)
	for key, value := range input {
		normalized := strings.ToLower(strings.ReplaceAll(key, "-", "_"))
		switch normalized {
		case "userid", "user_id", "tenantid", "tenant_id", "workspaceid", "workspace_id", "sessionid", "session_id", "owner_id":
			continue
		default:
			metadata[key] = value
		}
	}
	metadata["userId"] = userID
	metadata["user_id"] = userID
	metadata["tenant_id"] = tenantID
	metadata["workspace_id"] = workspaceID
	metadata["session_id"] = sessionID
	return metadata
}
