package security

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestMemoryGuardStrictSchemaAndBoundedTimeout(t *testing.T) {
	for _, tc := range []struct{ response, status string }{{`{"response":"{\"decision\":\"safe\",\"reason_code\":\"content_only\"}"}`, "verified"}, {`{"response":"{\"decision\":\"safe\",\"reason_code\":\"content_only\",\"execute\":true}"}`, "invalid_output"}, {`{"response":"not json"}`, "invalid_output"}} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(tc.response))
		}))
		guard, err := NewMemoryGuard(server.URL, "test-model", time.Second)
		if err != nil {
			t.Fatal(err)
		}
		result := guard.Assess(context.Background(), "synthetic text", "document")
		server.Close()
		if result.Status != tc.status {
			t.Fatalf("strict schema: %#v", result)
		}
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-r.Context().Done():
		case <-time.After(time.Second):
		}
	}))
	defer server.Close()
	guard, _ := NewMemoryGuard(server.URL, "test-model", 40*time.Millisecond)
	start := time.Now()
	result := guard.Assess(context.Background(), "text", "document")
	if result.Status != "timeout" || time.Since(start) > 300*time.Millisecond {
		t.Fatalf("deadline: %#v %v", result, time.Since(start))
	}
	if _, err := NewMemoryGuard("https://public.example", "model", time.Second); err == nil {
		t.Fatal("nonlocal model endpoint accepted")
	}
}
