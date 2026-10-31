package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/contextkeeper/service/internal/config"
	"github.com/contextkeeper/service/internal/security"
	"github.com/contextkeeper/service/internal/services"
	"github.com/contextkeeper/service/internal/store"
	"github.com/gin-gonic/gin"
)

func TestMemoryMetadataUsesServerScope(t *testing.T) {
	metadata := memoryMetadata(map[string]interface{}{
		"tenant_id":   "attacker-tenant",
		"workspaceId": "attacker-workspace",
		"user_id":     "attacker",
		"session_id":  "attacker-session",
		"note":        "kept",
	}, "user-a", "tenant-a", "workspace-a", "session-a")
	if metadata["tenant_id"] != "tenant-a" || metadata["workspace_id"] != "workspace-a" || metadata["user_id"] != "user-a" || metadata["session_id"] != "session-a" {
		t.Fatalf("server scope was not applied: %#v", metadata)
	}
	if metadata["note"] != "kept" {
		t.Fatalf("non-scope metadata was discarded: %#v", metadata)
	}
}

func TestMemoryIngestRejectsCrossUserSessionBeforeAnalysis(t *testing.T) {
	t.Setenv("LLM_DRIVEN_ENABLED", "false")
	t.Setenv("SECURITY_ENCRYPTION_SECRET", "memory-api-test-secret-with-sufficient-length")
	storePath := t.TempDir()
	sessionStore, err := store.NewSessionStore(storePath)
	if err != nil {
		t.Fatalf("create session store: %v", err)
	}
	if err := sessionStore.EnsureSessionOwner("session-a", "user-a"); err != nil {
		t.Fatalf("seed session owner: %v", err)
	}
	base := services.NewContextService(nil, sessionStore, &config.Config{})
	contextService := services.NewLLMDrivenContextServiceWithEngines(base, nil)
	securityService, err := security.NewSecurityService("../../config/security_policy.yaml", t.TempDir()+"/audit.log")
	if err != nil {
		t.Fatalf("create security service: %v", err)
	}
	t.Cleanup(func() { _ = securityService.Close() })
	handler := &Handler{contextService: contextService, securityService: securityService}

	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/v1/memory/ingest", func(c *gin.Context) {
		c.Set("user_id", "user-b")
		c.Set("tenant_id", "tenant-b")
		c.Set("workspace_id", "workspace-b")
		handler.HandleMemoryIngest(c)
	})
	recorder := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/api/v1/memory/ingest", strings.NewReader(`{"tenant_id":"tenant-a","workspace_id":"workspace-a","session_id":"session-a","content":"normal agent memory"}`))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(recorder, req)
	if recorder.Code != http.StatusForbidden {
		t.Fatalf("status = %d, want %d; body=%s", recorder.Code, http.StatusForbidden, recorder.Body.String())
	}
	owner, err := sessionStore.GetSessionOwner("session-a")
	if err != nil || owner != "user-a" {
		t.Fatalf("session owner changed: owner=%q err=%v", owner, err)
	}
}

func TestMemoryIngestEnvelopeUsesJWTScope(t *testing.T) {
	t.Setenv("LLM_DRIVEN_ENABLED", "false")
	t.Setenv("SECURITY_ENCRYPTION_SECRET", "memory-api-test-secret-with-sufficient-length")
	sessionStore, err := store.NewSessionStore(t.TempDir())
	if err != nil {
		t.Fatalf("create session store: %v", err)
	}
	base := services.NewContextService(nil, sessionStore, &config.Config{})
	contextService := services.NewLLMDrivenContextServiceWithEngines(base, nil)
	securityService, err := security.NewSecurityService("../../config/security_policy.yaml", t.TempDir()+"/audit.log")
	if err != nil {
		t.Fatalf("create security service: %v", err)
	}
	t.Cleanup(func() { _ = securityService.Close() })
	handler := &Handler{contextService: contextService, securityService: securityService}

	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/v1/memory/ingest", func(c *gin.Context) {
		c.Set("user_id", "user-a")
		c.Set("tenant_id", "tenant-a")
		c.Set("workspace_id", "workspace-a")
		handler.HandleMemoryIngest(c)
	})
	recorder := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/api/v1/memory/ingest", strings.NewReader(`{"tenant_id":"attacker-tenant","workspace_id":"attacker-workspace","session_id":"new-session","content":"normal agent memory","persist":false}`))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(recorder, req)
	if recorder.Code != http.StatusOK {
		t.Fatalf("status = %d, body=%s", recorder.Code, recorder.Body.String())
	}
	var payload struct {
		Envelope struct {
			TenantID    string `json:"tenant_id"`
			WorkspaceID string `json:"workspace_id"`
		} `json:"envelope"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &payload); err != nil {
		t.Fatal(err)
	}
	if payload.Envelope.TenantID != "tenant-a" || payload.Envelope.WorkspaceID != "workspace-a" {
		t.Fatalf("client scope overrode JWT scope: %+v", payload.Envelope)
	}
}

func TestMemoryRetrieveRejectsCrossUserSession(t *testing.T) {
	storePath := t.TempDir()
	sessionStore, err := store.NewSessionStore(storePath)
	if err != nil {
		t.Fatalf("create session store: %v", err)
	}
	if err := sessionStore.EnsureSessionOwner("session-a", "user-a"); err != nil {
		t.Fatalf("seed session owner: %v", err)
	}
	base := services.NewContextService(nil, sessionStore, &config.Config{})
	contextService := services.NewLLMDrivenContextServiceWithEngines(base, nil)
	handler := &Handler{contextService: contextService}
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/v1/memory/retrieve", func(c *gin.Context) {
		c.Set("user_id", "user-b")
		handler.HandleMemoryRetrieve(c)
	})
	recorder := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/api/v1/memory/retrieve", strings.NewReader(`{"session_id":"session-a","query":"secret"}`))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(recorder, req)
	if recorder.Code != http.StatusForbidden {
		t.Fatalf("status = %d, want %d; body=%s", recorder.Code, http.StatusForbidden, recorder.Body.String())
	}
	owner, err := sessionStore.GetSessionOwner("session-a")
	if err != nil || owner != "user-a" {
		t.Fatalf("session owner changed: owner=%q err=%v", owner, err)
	}
}

func TestMemoryOutputRedactDoesNotReturnOriginalContent(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/api/v1/memory/output-redact", func(c *gin.Context) {
		c.Set("user_id", "agent-user")
		(&Handler{}).HandleMemoryOutputRedact(c)
	})
	request := httptest.NewRequest(http.MethodPost, "/api/v1/memory/output-redact", strings.NewReader(`{"content":"Contact me at 18291810799"}`))
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	if strings.Contains(response.Body.String(), "18291810799") || !strings.Contains(response.Body.String(), "redacted_content") || !strings.Contains(response.Body.String(), "input_sha256") {
		t.Fatalf("output redaction leaked source or omitted evidence: %s", response.Body.String())
	}
}

func TestAnnotateContractFusionMetadataDoesNotCountTimelineAsGraph(t *testing.T) {
	metadata := map[string]interface{}{
		"retrieval_fusion_mode":   "rrf_3_sources",
		"source_latency_ms":       map[string]int64{"vector": 8, "bm25": 3, "knowledge": 6, "timeline": 2},
		"source_candidate_counts": map[string]int{"vector": 2, "bm25": 1, "knowledge": 1, "timeline": 1},
		"retrieval_contract_sources": map[string]interface{}{
			"vector": "success", "bm25": "success", "graph_2hop": "unavailable",
		},
	}
	annotateContractFusionMetadata(metadata)
	// Availability of two lanes is not evidence that the generic fusion ran.
	// The legacy pipeline must retain its explicit compatibility status.
	if got := metadata["retrieval_contract_fusion_mode"]; got != "legacy_fusion_compatibility" {
		t.Fatalf("contract fusion mode = %#v, want legacy_fusion_compatibility", got)
	}
	if got := metadata["retrieval_contract_execution_status"]; got != "not_executed" {
		t.Fatalf("legacy metadata must not claim generic retrieval execution: %#v", got)
	}
	if reason, _ := metadata["retrieval_contract_fallback_reason"].(string); reason == "" {
		t.Fatal("legacy compatibility must include the missing-source-candidates reason")
	}
	if got := metadata["retrieval_legacy_fusion_mode"]; got != "rrf_3_sources" {
		t.Fatalf("legacy fusion mode was not preserved: %#v", got)
	}
	latencies, ok := metadata["retrieval_contract_source_latency_ms"].(map[string]interface{})
	if !ok || latencies["vector"] != int64(8) || latencies["bm25"] != int64(3) || latencies["graph_2hop"] != int64(0) {
		t.Fatalf("contract source latencies are missing or misattributed: %#v", metadata["retrieval_contract_source_latency_ms"])
	}
	counts, ok := metadata["retrieval_contract_source_candidate_counts"].(map[string]interface{})
	if !ok || counts["vector"] != 2 || counts["bm25"] != 1 || counts["graph_2hop"] != 0 {
		t.Fatalf("contract source candidate counts are missing or misattributed: %#v", metadata["retrieval_contract_source_candidate_counts"])
	}
}

func TestScopedGraphEpisodeIDSeparatesTenants(t *testing.T) {
	a := scopedGraphEpisodeID("tenant-a", "workspace", "owner", "session", "doc")
	b := scopedGraphEpisodeID("tenant-b", "workspace", "owner", "session", "doc")
	if a == b || len(a) != len("episode-")+64 || len(b) != len("episode-")+64 {
		t.Fatalf("scoped graph IDs are not deterministic and tenant scoped: %q %q", a, b)
	}
	if a != scopedGraphEpisodeID("tenant-a", "workspace", "owner", "session", "doc") {
		t.Fatal("scoped graph ID is not deterministic")
	}
}
