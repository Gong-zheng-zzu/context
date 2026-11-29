package api

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/contextkeeper/service/internal/services"
	"github.com/gin-gonic/gin"
)

func newAuditChain(t *testing.T) *services.AuditChain {
	t.Helper()
	chain, err := services.NewAuditChain(filepath.Join(t.TempDir(), "audit", "events.jsonl"))
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	if _, err := chain.Append(map[string]any{"stage": "memory_ingest", "status": "completed", "trace_id": "trace-a"}); err != nil {
		t.Fatalf("Append() error = %v", err)
	}
	if _, err := chain.Append(map[string]any{"stage": "memory_retrieve", "status": "completed", "trace_id": "trace-b"}); err != nil {
		t.Fatalf("Append() error = %v", err)
	}
	return chain
}

func auditVerifyContext(recorder *httptest.ResponseRecorder, userID, role string) *gin.Context {
	ctx, _ := gin.CreateTestContext(recorder)
	ctx.Request = httptest.NewRequest(http.MethodGet, "/api/v1/audit/verify", nil)
	ctx.Set("traceId", "trace-verify-001")
	if userID != "" {
		ctx.Set("user_id", userID)
	}
	if role != "" {
		ctx.Set("role", role)
	}
	return ctx
}

func TestAuditChainVerifyAllowsEvaluationAccountWithoutRole(t *testing.T) {
	gin.SetMode(gin.TestMode)
	t.Setenv("EVAL_USER_ID", "eval_user_001")

	recorder := httptest.NewRecorder()
	handler := &Handler{auditChain: newAuditChain(t)}
	handler.HandleAuditChainVerify(auditVerifyContext(recorder, "eval_user_001", ""))

	if recorder.Code != http.StatusOK {
		t.Fatalf("评测账号校验状态 = %d, body = %s", recorder.Code, recorder.Body.String())
	}
	body := recorder.Body.String()
	for _, want := range []string{`"entries":2`, `"head_hash"`, `"status":"verified"`} {
		if !strings.Contains(body, want) {
			t.Fatalf("响应缺少 %s：%s", want, body)
		}
	}
}

func TestAuditChainVerifyAcceptsOperatorRole(t *testing.T) {
	gin.SetMode(gin.TestMode)
	t.Setenv("EVAL_USER_ID", "eval_user_001")

	recorder := httptest.NewRecorder()
	handler := &Handler{auditChain: newAuditChain(t)}
	handler.HandleAuditChainVerify(auditVerifyContext(recorder, "auditor-9", "security_auditor"))

	if recorder.Code != http.StatusOK {
		t.Fatalf("审计员校验状态 = %d, body = %s", recorder.Code, recorder.Body.String())
	}
}

func TestAuditChainVerifyRejectsUnprivilegedUser(t *testing.T) {
	gin.SetMode(gin.TestMode)
	t.Setenv("EVAL_USER_ID", "eval_user_001")

	recorder := httptest.NewRecorder()
	handler := &Handler{auditChain: newAuditChain(t)}
	handler.HandleAuditChainVerify(auditVerifyContext(recorder, "caregiver-2", "caregiver"))

	if recorder.Code != http.StatusForbidden {
		t.Fatalf("普通账号校验状态 = %d, want 403", recorder.Code)
	}
}

func TestAuditChainVerifyReportsBrokenChain(t *testing.T) {
	gin.SetMode(gin.TestMode)
	t.Setenv("EVAL_USER_ID", "eval_user_001")

	path := filepath.Join(t.TempDir(), "audit", "events.jsonl")
	chain, err := services.NewAuditChain(path)
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	for _, stage := range []string{"memory_ingest", "memory_retrieve"} {
		if _, err := chain.Append(map[string]string{"stage": stage}); err != nil {
			t.Fatalf("Append() error = %v", err)
		}
	}
	contents, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("ReadFile() error = %v", err)
	}
	if err := os.WriteFile(path, []byte(strings.Replace(string(contents), "memory_retrieve", "memory_altered", 1)), 0o600); err != nil {
		t.Fatalf("WriteFile() error = %v", err)
	}

	recorder := httptest.NewRecorder()
	(&Handler{auditChain: chain}).HandleAuditChainVerify(auditVerifyContext(recorder, "eval_user_001", ""))

	if recorder.Code != http.StatusConflict {
		t.Fatalf("断裂链应返回 409，实际 %d, body = %s", recorder.Code, recorder.Body.String())
	}
	if !strings.Contains(recorder.Body.String(), "entry 2") {
		t.Fatalf("错误信息应带行号：%s", recorder.Body.String())
	}
}

func TestAuditTraceSurfacesEventHashAtTopLevel(t *testing.T) {
	gin.SetMode(gin.TestMode)
	competitionTraceEvidence = &traceEvidenceCache{entries: make(map[string]TraceEvidence)}

	seed, _ := gin.CreateTestContext(httptest.NewRecorder())
	seed.Request = httptest.NewRequest(http.MethodGet, "/trace/trace-hash-001", nil)
	seed.Set("user_id", "user-a")
	seed.Set("traceId", "trace-hash-001")
	rememberTraceEvidence(seed, "memory_ingest", "completed", time.Unix(20, 0), time.Unix(21, 0), map[string]interface{}{
		"audit_event_hash": "abc123def456",
		"decision":         "allow",
	})

	recorder := httptest.NewRecorder()
	ctx, _ := gin.CreateTestContext(recorder)
	ctx.Request = httptest.NewRequest(http.MethodGet, "/trace/trace-hash-001", nil)
	ctx.Params = gin.Params{{Key: "trace_id", Value: "trace-hash-001"}}
	ctx.Set("user_id", "user-a")
	(&Handler{}).HandleAuditTrace(ctx)

	if recorder.Code != http.StatusOK {
		t.Fatalf("状态 = %d, body = %s", recorder.Code, recorder.Body.String())
	}
	if !strings.Contains(recorder.Body.String(), `"audit_event_hash":"abc123def456"`) {
		t.Fatalf("审计哈希未提到顶层：%s", recorder.Body.String())
	}
}
