package gateway

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestCredentialProxyConsistentMappingAndIsolation(t *testing.T) {
	proxy := NewCredentialProxy()
	key := "sk-live-ABCDEFGHIJKLMN0123456789"
	text1 := "use api key " + key + " and phone 13800138000"
	masked1, _ := proxy.MaskSecrets("s1", text1)
	masked2, _ := proxy.MaskSecrets("s1", text1+" plus "+key)
	if strings.Contains(masked1, key) || strings.Contains(masked1, "13800138000") {
		t.Fatalf("secret leaked into masked text: %s", masked1)
	}
	firstToken := ""
	for _, field := range strings.Fields(masked1) {
		if strings.HasPrefix(field, "<SECRET_") {
			firstToken = strings.Trim(field, " ")
			break
		}
	}
	if firstToken == "" || !strings.Contains(masked2, firstToken) {
		t.Fatalf("mapping not consistent within session: %q vs %q", masked1, masked2)
	}
	otherValue := "sk-live-ZZZZZZZZ99999999YYYYYYYY"
	maskedOtherSession, _ := proxy.MaskSecrets("s2", otherValue) // <SECRET_001> in s2
	// 在 s1 中 <SECRET_001> 已绑定 key，因此 s2 的占位符在 s1 中解析只能得到 s1 的值，绝不得泄露 s2 的 otherValue。
	resolved, _ := proxy.ResolveForExecution("s1", maskedOtherSession)
	if strings.Contains(resolved, otherValue) {
		t.Fatal("cross-session placeholder leaked another session's secret")
	}
	if got := proxy.CountLeaks("s1", masked1); got != 0 {
		t.Fatalf("leaks in masked context: %d", got)
	}
}

func TestGatewaySemanticMaskingKeepsSecretOutOfUpstreamAndResolvesAtExecution(t *testing.T) {
	// 云密钥前缀会被网关上游前的威胁规则直接拦截（见 gateway_test.go）；
	// 本用例验证手机号这类需要"保持语义但不让真实值出域"的场景。
	secret := "13800138000"
	var upstreamBody string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var payload map[string]any
		_ = json.NewDecoder(r.Body).Decode(&payload)
		raw, _ := json.Marshal(payload)
		upstreamBody = string(raw)
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"id":"r1","choices":[{"message":{"content":"ok"}}]}`))
	}))
	defer server.Close()
	g, err := New(Config{Enabled: true, SemanticMasking: true, DefaultProvider: "openai", Timeout: time.Second, Providers: map[string]ProviderConfig{"openai": {Name: "openai", Kind: "openai_compatible", BaseURL: server.URL, APIKey: "k", AllowedModels: map[string]struct{}{"m": {}}, Enabled: true}}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	resp, err := g.Complete(context.Background(), ChatRequest{Provider: "openai", Model: "m", SessionID: "s-sec", Messages: []Message{{Role: "user", Content: "Deploy using " + secret}}})
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(upstreamBody, secret) {
		t.Fatalf("real secret reached upstream: %s", upstreamBody)
	}
	if !strings.Contains(upstreamBody, "PHONE_001") {
		t.Fatalf("placeholder missing in upstream: %s", upstreamBody)
	}
	if !resp.Redacted {
		t.Fatal("expected Redacted=true")
	}
	restored, count := g.Proxy().ResolveForExecution("s-sec", "contact <PHONE_001>")
	if count != 1 || !strings.Contains(restored, secret) {
		t.Fatalf("expected placeholder resolved at execution boundary, got %q count=%d", restored, count)
	}
}

func TestNativeToolCallsParsedForAllProviders(t *testing.T) {
	cases := []struct {
		kind string
		body string
	}{
		{"openai_compatible", `{"id":"x1","choices":[{"message":{"content":"","tool_calls":[{"id":"call_1","type":"function","function":{"name":"read_project_file","arguments":"{\"path\":\"a.go\"}"}}]}}]}`},
		{"anthropic", `{"id":"msg_1","content":[{"type":"tool_use","id":"toolu_1","name":"read_project_file","input":{"path":"a.go"}}]}`},
		{"ollama", `{"model":"m","message":{"content":"","tool_calls":[{"function":{"name":"read_project_file","arguments":{"path":"a.go"}}}]}}`},
	}
	for _, tc := range cases {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			var payload map[string]any
			_ = json.NewDecoder(r.Body).Decode(&payload)
			if _, ok := payload["tools"]; !ok {
				t.Errorf("%s: tools schema not sent to provider: %v", tc.kind, payload)
			}
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(tc.body))
		}))
		g, err := New(Config{Enabled: true, DefaultProvider: "p", Timeout: time.Second, Providers: map[string]ProviderConfig{"p": {Name: "p", Kind: tc.kind, BaseURL: server.URL, APIKey: "k", AllowedModels: map[string]struct{}{"m": {}}, Enabled: true}}, AllowedTools: map[string]struct{}{"read_project_file": {}}}, nil)
		if err != nil {
			t.Fatal(err)
		}
		resp, err := g.Complete(context.Background(), ChatRequest{Provider: "p", Model: "m", SessionID: "s", Tools: []ToolSpec{{Name: "read_project_file"}}, Messages: []Message{{Role: "user", Content: "read a.go"}}})
		server.Close()
		if err != nil {
			t.Fatalf("%s: %v", tc.kind, err)
		}
		if len(resp.ToolCalls) != 1 || resp.ToolCalls[0].Name != "read_project_file" || resp.ToolCalls[0].Executed || !resp.ToolApprovalNeeded {
			t.Fatalf("%s: unexpected tool calls: %+v", tc.kind, resp.ToolCalls)
		}
		if !strings.Contains(resp.ToolCalls[0].ArgumentsJSON, "a.go") {
			t.Fatalf("%s: arguments missing: %+v", tc.kind, resp.ToolCalls[0])
		}
	}
}
