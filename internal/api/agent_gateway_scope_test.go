package api

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/contextkeeper/service/internal/gateway"
	"github.com/gin-gonic/gin"
)

func TestToolIntentTenantScopeIsolationAndExecuteBody(t *testing.T) {
	gin.SetMode(gin.TestMode)
	rootDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(rootDir, "a.txt"), []byte("hello workspace"), 0600); err != nil {
		t.Fatal(err)
	}
	svc, err := gateway.NewToolApprovalService(rootDir, time.Minute, map[string]string{"read_project_file": "medium"})
	if err != nil {
		t.Fatal(err)
	}
	h := &Handler{toolApprovals: svc}
	r := gin.New()
	group := r.Group("/api")
	group.Use(func(c *gin.Context) {
		c.Set("user_id", c.GetHeader("X-Test-User"))
		c.Set("tenant_id", c.GetHeader("X-Test-Tenant"))
		c.Set("workspace_id", c.GetHeader("X-Test-Workspace"))
		c.Set("role", c.GetHeader("X-Test-Role"))
	})
	h.RegisterAgentGatewayRoutes(group)

	do := func(method, path, body, user, tenant, workspace, role string) (*httptest.ResponseRecorder, map[string]interface{}) {
		req := httptest.NewRequest(method, path, bytes.NewBufferString(body))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("X-Test-User", user)
		req.Header.Set("X-Test-Tenant", tenant)
		req.Header.Set("X-Test-Workspace", workspace)
		req.Header.Set("X-Test-Role", role)
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)
		var parsed map[string]interface{}
		_ = json.Unmarshal(w.Body.Bytes(), &parsed)
		return w, parsed
	}

	w, created := do("POST", "/api/v1/tools/intents", `{"name":"read_project_file","arguments":{"path":"a.txt"},"session_id":"s1","agent_id":"ag1"}`, "owner", "tenant-a", "ws-a", "evaluator")
	if w.Code != http.StatusAccepted {
		t.Fatalf("create: %d %s", w.Code, w.Body.String())
	}
	iid := created["intent"].(map[string]interface{})["intent_id"].(string)

	// Foreign tenant admin must be denied on all single-intent endpoints with non-empty JSON bodies.
	if w, _ = do("POST", "/api/v1/tools/intents/"+iid+"/approve", `{}`, "foreign", "tenant-b", "ws-b", "admin"); w.Code != http.StatusForbidden {
		t.Fatalf("foreign approve: %d %s", w.Code, w.Body.String())
	}
	if w, _ = do("POST", "/api/v1/tools/intents/"+iid+"/execute", `{"execution_token":"exec-foreign"}`, "foreign", "tenant-b", "ws-b", "admin"); w.Code != http.StatusForbidden {
		t.Fatalf("foreign execute: %d %s", w.Code, w.Body.String())
	}
	if w, _ = do("POST", "/api/v1/tools/intents/"+iid+"/reject", `{"reason":"foreign"}`, "foreign", "tenant-b", "ws-b", "admin"); w.Code != http.StatusForbidden {
		t.Fatalf("foreign reject: %d %s", w.Code, w.Body.String())
	}
	if w, _ = do("GET", "/api/v1/tools/intents/"+iid+"/audit", "", "foreign", "tenant-b", "ws-b", "admin"); w.Code != http.StatusForbidden {
		t.Fatalf("foreign audit: %d %s", w.Code, w.Body.String())
	}

	// Non-admin role denial with a JSON body also returns 403 cleanly.
	if w, _ = do("POST", "/api/v1/tools/intents/"+iid+"/approve", `{}`, "peer", "tenant-a", "ws-a", "evaluator"); w.Code != http.StatusForbidden {
		t.Fatalf("non-admin approve: %d %s", w.Code, w.Body.String())
	}

	// Valid same-tenant approval and execution must still bind JSON body after scope check.
	_, ap := do("POST", "/api/v1/tools/intents/"+iid+"/approve", `{}`, "approver", "tenant-a", "ws-a", "admin")
	token, _ := ap["intent"].(map[string]interface{})["execution_token"].(string)
	if token == "" {
		t.Fatalf("approve missing execution token: %v", ap)
	}
	w, _ = do("POST", "/api/v1/tools/intents/"+iid+"/execute", `{"execution_token":"`+token+`"}`, "owner", "tenant-a", "ws-a", "evaluator")
	if w.Code != http.StatusOK {
		t.Fatalf("owner execute after scope check returned %d (body drained on success path?): %s", w.Code, w.Body.String())
	}
}
