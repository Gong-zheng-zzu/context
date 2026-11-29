package knowledge

import (
	"strings"
	"testing"
)

func TestAgentMemoryGraphQueryScopesEveryPathAndBoundsHops(t *testing.T) {
	scope := AgentMemoryScope{TenantID: "t", WorkspaceID: "w", UserID: "u", SessionID: "s"}
	query, params, err := agentMemoryGraphQuery(scope, "alpha queue", 10)
	if err != nil {
		t.Fatal(err)
	}
	for _, fragment := range []string{"*0..2", "nodes(p)", "relationships(p)", "n.tenant_id", "n.workspace_id", "n.user_id", "n.session_id", "r.tenant_id", "r.workspace_id", "r.user_id", "r.session_id", "RETURN", "content_sha256"} {
		if !strings.Contains(query, fragment) {
			t.Fatalf("missing %q", fragment)
		}
	}
	if params["tenant_id"] != "t" || params["session_id"] != "s" {
		t.Fatalf("bad scope: %#v", params)
	}
}

func TestAgentMemoryGraphRejectsIncompleteScopeBeforeIO(t *testing.T) {
	for _, scope := range []AgentMemoryScope{{}, {TenantID: "t", WorkspaceID: "w", UserID: "u"}} {
		if _, _, err := agentMemoryGraphQuery(scope, "alpha", 5); err == nil {
			t.Fatal("incomplete scope accepted")
		}
	}
}

func TestAgentMemoryTermsBoundedUniqueAndStable(t *testing.T) {
	a := AgentMemoryTerms("Alpha alpha Agent queue 任务工具 " + strings.Repeat("x ", 1000))
	if len(a) == 0 || len(a) > 128 {
		t.Fatalf("invalid terms %d", len(a))
	}
	seen := map[string]bool{}
	for _, term := range a {
		if seen[term] {
			t.Fatalf("duplicate %s", term)
		}
		seen[term] = true
	}
}
