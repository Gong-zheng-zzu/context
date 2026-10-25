package api

import (
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestRoleDemoAccountsContract(t *testing.T) {
	t.Setenv("DEMO_AUTH_CREDENTIALS", "family_001:never-return-this")
	t.Setenv("DEMO_AUTH_ROLE_CREDENTIALS", "family_001:never-return-this:family")
	router := gin.New()
	RegisterRoleRoutes(nil, router.Group("/api"))
	for _, tc := range []struct {
		role   string
		status int
	}{{"family", 200}, {"doctor", 200}, {"admin", 400}, {"", 400}} {
		w := httptest.NewRecorder()
		router.ServeHTTP(w, httptest.NewRequest("GET", "/api/role/demo-accounts?role="+tc.role, nil))
		if w.Code != tc.status || strings.Contains(w.Body.String(), "never-return-this") {
			t.Fatalf("unexpected response for %q: %d %s", tc.role, w.Code, w.Body.String())
		}
		if tc.role == "family" && !strings.Contains(w.Body.String(), "family_001") {
			t.Fatal("configured family identity missing")
		}
		if tc.role == "doctor" && strings.Contains(w.Body.String(), "family_001") {
			t.Fatal("role filter must apply")
		}
		if w.Header().Get("Cache-Control") != "no-store" {
			t.Fatal("configuration discovery must not be cached")
		}
	}
}
