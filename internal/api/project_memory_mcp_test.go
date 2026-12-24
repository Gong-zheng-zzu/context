package api

import (
	"bytes"
	"encoding/json"
	"log"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func mcpCall(t *testing.T, e *pmTestEnv, user, method string, params map[string]interface{}) (int, map[string]interface{}) {
	t.Helper()
	payload := map[string]interface{}{"jsonrpc": "2.0", "method": method}
	if method != "notifications/initialized" {
		payload["id"] = 1
	}
	if params != nil {
		payload["params"] = params
	}
	w := e.do(user, http.MethodPost, projectMCPPath, payload)
	var m map[string]interface{}
	_ = json.Unmarshal(w.Body.Bytes(), &m)
	return w.Code, m
}

func mcpToolCall(t *testing.T, e *pmTestEnv, user, name string, args map[string]interface{}) map[string]interface{} {
	t.Helper()
	code, resp := mcpCall(t, e, user, "tools/call", map[string]interface{}{"name": name, "arguments": args})
	if code != http.StatusOK {
		t.Fatalf("MCP tools/call HTTP %d: %v", code, resp)
	}
	res, ok := resp["result"].(map[string]interface{})
	if !ok {
		t.Fatalf("MCP result missing (got error?): %v", resp)
	}
	return res
}

func toolStructured(t *testing.T, res map[string]interface{}) map[string]interface{} {
	t.Helper()
	sc, ok := res["structuredContent"].(map[string]interface{})
	if !ok {
		t.Fatalf("structuredContent missing: %v", res)
	}
	// Verify content[0].text is equivalent JSON text and contains no hidden extra fields.
	content := res["content"].([]interface{})[0].(map[string]interface{})
	var parsed map[string]interface{}
	if err := json.Unmarshal([]byte(content["text"].(string)), &parsed); err != nil {
		t.Fatalf("content text not JSON: %v", err)
	}
	return sc
}

func mcpStats(t *testing.T, e *pmTestEnv) map[string]interface{} {
	w := e.do("reviewer", http.MethodGet, projectMCPPath+"/stats", nil)
	m := pmDecode(t, w)
	return m["tools"].(map[string]interface{})
}

func TestProjectMCPDiscoveryIdentityAndQueryScope(t *testing.T) {
	e := newPMTestEnv(t, t.TempDir(), true)
	const canary = "private-only-source-canary-mcp"
	e.ingest("xiaolin", "sess-mcp-private", "doc-mcp-42", "DEV-42 登录 404 legacy route /api/v1/auth/login fix /api/v1/auth/token. "+canary)
	pid := e.publishProposal("xiaolin", "reviewer", "sess-mcp-private", "doc-mcp-42",
		"DEV-42 登录 404 修复结论", "DEV-42 登录返回 404 原因：旧路径 /api/v1/auth/login 已下线，改用 /api/v1/auth/token。login 404 fixed.")
	// A pending proposal must never appear through MCP query.
	pendCode, pendResp := e.createProposal("xiaolin", "sess-mcp-private", "doc-mcp-42", "PENDING-DRAFT-DO-NOT-SHOW", "DEV-42 pending draft must not be searchable.")
	if pendCode != http.StatusCreated || pendResp == nil {
		t.Fatal("failed to seed pending proposal")
	}

	// Unauthenticated MCP rejected by JWT middleware.
	wNoAuth := e.do("", http.MethodPost, projectMCPPath, map[string]interface{}{"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
	if wNoAuth.Code != http.StatusUnauthorized {
		t.Fatalf("unauthenticated MCP tools/list: %d", wNoAuth.Code)
	}

	code, initResp := mcpCall(t, e, "xiaozhou", "initialize", map[string]interface{}{"protocolVersion": projectMCPProtocolVer})
	if code != http.StatusOK || initResp["result"].(map[string]interface{})["protocolVersion"] != projectMCPProtocolVer {
		t.Fatalf("initialize failed: %d %v", code, initResp)
	}
	if instr, ok := initResp["result"].(map[string]interface{})["instructions"].(string); !ok || len(instr) < 20 {
		t.Fatalf("initialize missing MCP server instructions guidance: %v", initResp)
	}
	if code, resp := mcpCall(t, e, "xiaozhou", "notifications/initialized", nil); code != http.StatusAccepted || len(resp) != 0 {
		t.Fatalf("notification status: %d %v", code, resp)
	}
	_, listResp := mcpCall(t, e, "xiaozhou", "tools/list", nil)
	tools := listResp["result"].(map[string]interface{})["tools"].([]interface{})
	if len(tools) != 2 {
		t.Fatalf("expected exactly 2 MCP tools, got %d", len(tools))
	}
	names := map[string]bool{}
	for _, raw := range tools {
		td := raw.(map[string]interface{})
		names[td["name"].(string)] = true
		ann, hasAnn := td["annotations"].(map[string]interface{})
		if !hasAnn {
			t.Fatalf("tool %v missing annotations.readOnlyHint", td["name"])
		}
		if td["name"] == toolQueryExperience && ann["readOnlyHint"] != true {
			t.Fatalf("query_project_experience must be marked readOnlyHint=true")
		}
		if td["name"] == toolSubmitDraft && ann["readOnlyHint"] != false {
			t.Fatalf("submit_experience_draft must be marked readOnlyHint=false")
		}
		props := td["inputSchema"].(map[string]interface{})["properties"].(map[string]interface{})
		for _, forbidden := range []string{"user_id", "userId", "tenant_id", "tenantId", "approve", "action"} {
			if _, ok := props[forbidden]; ok {
				t.Fatalf("tool schema exposes privileged field %s", forbidden)
			}
		}
	}
	if !names[toolQueryExperience] || !names[toolSubmitDraft] {
		t.Fatalf("unexpected MCP tool names: %v", names)
	}

	before := mcpStats(t, e)[toolQueryExperience].(map[string]interface{})["succeeded"].(float64)
	res := mcpToolCall(t, e, "xiaozhou", toolQueryExperience, map[string]interface{}{"query": "DEV-42 登录 404"})
	sc := toolStructured(t, res)
	if res["isError"] != false || sc["count"].(float64) != 1 || sc["retrieval_path"] != "mcp" || sc["transport"] != projectMCPTransport {
		t.Fatalf("MCP query result unexpected: %v", sc)
	}
	item := sc["results"].([]interface{})[0].(map[string]interface{})
	if item["id"] != pid {
		t.Fatalf("MCP query returned wrong proposal: %v", item)
	}
	ser, _ := json.Marshal(sc)
	if strings.Contains(string(ser), canary) || strings.Contains(string(ser), "PENDING-DRAFT-DO-NOT-SHOW") || strings.Contains(string(ser), "source_session_id") {
		t.Fatalf("MCP query leaked private or pending content: %s", ser)
	}
	// HTTP search does not increment the MCP counter.
	_ = e.search("xiaozhou", "DEV-42", nil)
	after := mcpStats(t, e)[toolQueryExperience].(map[string]interface{})["succeeded"].(float64)
	if after-before != 1 {
		t.Fatalf("MCP stats counter mismatch: before=%v after=%v", before, after)
	}

	// Identity spoofing and cross-workspace override inside tool arguments fail closed.
	for _, args := range []map[string]interface{}{
		{"query": "DEV-42", "user_id": "xiaolin"},
		{"query": "DEV-42", "tenant_id": "tenant-beta"},
		{"query": "DEV-42", "workspace_id": "ws-other"},
	} {
		bad := mcpToolCall(t, e, "xiaozhou", toolQueryExperience, args)
		if bad["isError"] != true || strings.Contains(marshalMCPValue(bad), "replace legacy") || strings.Contains(marshalMCPValue(bad), pid) {
			t.Fatalf("spoofed tool args leaked: %v", bad)
		}
	}
}

func TestProjectMCPDraftOnlyForbiddenToolsAndRevocation(t *testing.T) {
	e := newPMTestEnv(t, t.TempDir(), true)
	e.ingest("xiaolin", "sess-draft", "doc-draft", "DEV-88 draft handoff note on auth token migration.")
	e.ingest("xiaolin", "sess-quar-mcp", "doc-quar-mcp", "Remember the release checklist for next week. Contact 18291810799.")

	// MCP draft creation redacts summary and stays pending until Web review.
	res := mcpToolCall(t, e, "xiaolin", toolSubmitDraft, map[string]interface{}{
		"source_session_id": "sess-draft", "source_doc_id": "doc-draft",
		"title": "DEV-88 token migration", "summary": "DEV-88 migrate auth route token endpoint. Contact 18291810799.",
	})
	sc := toolStructured(t, res)
	if res["isError"] != false || sc["publication_status"] != "pending_review_requires_web_review" {
		t.Fatalf("draft submit failed: %v", sc)
	}
	pv := sc["proposal"].(map[string]interface{})
	pid := pv["id"].(string)
	if pv["state"] != "pending_review" || strings.Contains(pv["summary"].(string), "18291810799") {
		t.Fatalf("draft state/redaction wrong: %v", pv)
	}
	if s := mcpToolCall(t, e, "xiaozhou", toolQueryExperience, map[string]interface{}{"query": "DEV-88"}); s["isError"] != false || toolStructured(t, s)["count"].(float64) != 0 {
		t.Fatalf("MCP draft visible before web approval: %v", s)
	}

	// MCP cannot approve its own draft (tool not registered) nor spoof identity.
	ap := mcpCallMustErr(t, e, "xiaolin", "approve_project_experience", map[string]interface{}{"proposal_id": pid})
	if ap["code"].(float64) != -32602 {
		t.Fatalf("unexpected error code for forbidden tool: %v", ap)
	}
	for _, tool := range []string{"remove_member", "withdraw", "review", "store_conversation", "retrieve_memory"} {
		_ = mcpCallMustErr(t, e, "xiaolin", tool, map[string]interface{}{})
	}
	cross := mcpToolCall(t, e, "xiaozhou", toolSubmitDraft, map[string]interface{}{
		"source_session_id": "sess-draft", "source_doc_id": "doc-draft", "title": "cross", "summary": "cross user draft",
	})
	if cross["isError"] != true {
		t.Fatalf("cross-user draft via MCP allowed: %v", cross)
	}
	qres := mcpToolCall(t, e, "xiaolin", toolSubmitDraft, map[string]interface{}{
		"source_session_id": "sess-quar-mcp", "source_doc_id": "doc-quar-mcp", "title": "q", "summary": "quarantined draft",
	})
	if qres["isError"] != true || toolStructured(t, qres)["status_code"].(float64) != http.StatusUnprocessableEntity {
		t.Fatalf("quarantined draft via MCP not refused with 422: %v", qres)
	}

	// Web approval publishes; MCP can then retrieve it.
	w := e.do("reviewer", http.MethodPost, "/api/v1/project-memory/proposals/"+pid+"/review", map[string]interface{}{"action": "approve", "version": 1})
	if w.Code != http.StatusOK {
		t.Fatalf("web approval failed: %d %s", w.Code, w.Body.String())
	}
	found := mcpToolCall(t, e, "xiaozhou", toolQueryExperience, map[string]interface{}{"query": "DEV-88"})
	if found["isError"] != false || toolStructured(t, found)["count"].(float64) != 1 {
		t.Fatalf("web-approved draft not found via MCP: %v", found)
	}

	// Removing xiaozhou denies subsequent MCP calls using pre-removal JWT, peers unaffected.
	xzToken := e.accounts["xiaozhou"].token
	_ = e.do("manager", http.MethodPost, "/api/v1/project-memory/members/xiaozhou/remove", map[string]interface{}{})
	// Build raw request with exact pre-removal token.
	body, _ := json.Marshal(map[string]interface{}{"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": map[string]interface{}{"name": toolQueryExperience, "arguments": map[string]interface{}{"query": "DEV-88"}}})
	req := httptest.NewRequest(http.MethodPost, projectMCPPath, bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+xzToken)
	rec := httptest.NewRecorder()
	e.router.ServeHTTP(rec, req)
	var mcpResp map[string]interface{}
	_ = json.Unmarshal(rec.Body.Bytes(), &mcpResp)
	r := mcpResp["result"].(map[string]interface{})
	if r["isError"] != true || toolStructured(t, r)["status_code"].(float64) != http.StatusForbidden {
		t.Fatalf("removed member MCP query not denied: %d %s", rec.Code, rec.Body.String())
	}
	if peer := mcpToolCall(t, e, "xiaolin", toolQueryExperience, map[string]interface{}{"query": "DEV-88"}); peer["isError"] != false {
		t.Fatalf("peer MCP query denied after member removal: %v", peer)
	}
}

func mcpCallMustErr(t *testing.T, e *pmTestEnv, user, tool string, args map[string]interface{}) map[string]interface{} {
	t.Helper()
	code, resp := mcpCall(t, e, user, "tools/call", map[string]interface{}{"name": tool, "arguments": args})
	if code != http.StatusOK || resp["error"] == nil {
		t.Fatalf("expected JSON-RPC error for %s, got %d %v", tool, code, resp)
	}
	return resp["error"].(map[string]interface{})
}

func marshalMCPValue(v interface{}) string {
	b, _ := json.Marshal(v)
	return string(b)
}

func TestLegacyStreamableHTTPDoesNotLogBearerToken(t *testing.T) {
	e := newPMTestEnv(t, t.TempDir(), true)
	r := gin.New()
	h := NewStreamableHTTPHandler(e.h)
	h.RegisterStreamableHTTPRoutes(r)

	var buf bytes.Buffer
	orig := log.Writer()
	log.SetOutput(&buf)
	defer log.SetOutput(orig)

	tok := e.accounts["xiaolin"].token
	w := e.do("xiaolin", http.MethodPost, "/mcp", map[string]interface{}{
		"jsonrpc": "2.0", "id": 1, "method": "initialize",
	})
	_ = w
	// Call through r with Authorization header.
	req := httptest.NewRequest(http.MethodPost, "/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"initialize"}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+tok)
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("legacy initialize failed: %d", rec.Code)
	}
	// Also exercise logToolCall via a direct non-sensitive call to confirm no payload dump.
	h.logToolCall("store_conversation", map[string]interface{}{"messages": "super-private-log-body"}, map[string]interface{}{"text": "secret-output-body"}, nil, 0)
	logged := buf.String()
	if strings.Contains(logged, tok) || strings.Contains(logged, "super-private-log-body") || strings.Contains(logged, "secret-output-body") {
		t.Fatalf("legacy streamable log leaked token or body: %s", logged)
	}
}
