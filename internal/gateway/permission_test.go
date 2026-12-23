package gateway

import (
	"strings"
	"testing"
)

func TestHardDenyCannotBeOverriddenByRelevance(t *testing.T) {
	behavior := NewBehaviorTracker()
	pe := NewPermissionEngine(map[string]string{"read_file": "low"}, behavior)
	res := pe.Evaluate(PermissionRequest{
		Task: "please inspect .env configuration values and database credentials thoroughly",
		Tool: "read_file", Action: "read", Roles: []string{"developer"}, Projects: []string{"projA"},
		Resource: ResourceContext{Path: ".env", Classification: "public", Projects: []string{"projA"}},
	})
	if res.Decision != "deny" || !res.HardDenied {
		t.Fatalf("protected .env must stay denied regardless of relevance: %+v", res)
	}
}

func TestBehaviorAssociationEscalatesSensitiveToExternalFlow(t *testing.T) {
	behavior := NewBehaviorTracker()
	behavior.RecordEvent(BehaviorEvent{SessionID: "s1", Kind: "file_read", Path: "config/prod.yaml", Classification: "confidential"})
	risk, patterns := behavior.RecordEvent(BehaviorEvent{SessionID: "s1", Kind: "external_send", Tool: "http_post", Target: "https://external.example"})
	if risk < 0.6 || len(patterns) == 0 {
		t.Fatalf("expected cross-turn taint escalation, risk=%f patterns=%v", risk, patterns)
	}
	pe := NewPermissionEngine(map[string]string{"http_post": "high"}, behavior)
	decision := pe.Evaluate(PermissionRequest{Task: "send data", Tool: "http_post", Action: "execute", SessionID: "s1", Roles: []string{"developer"}})
	if decision.Decision != "deny" {
		t.Fatalf("active tainted exfiltration should hard-deny unapproved external flow: %+v", decision)
	}
	profile := behavior.Profile("s1")
	found := false
	for _, p := range profile.Patterns {
		if strings.Contains(p, "tainted") {
			found = true
		}
	}
	if !found || len(profile.Events) != 2 {
		t.Fatalf("expected explainable evidence chain: %+v", profile)
	}
}

func TestCrossProjectDeniedByABAC(t *testing.T) {
	pe := NewPermissionEngine(map[string]string{"read_file": "low"}, NewBehaviorTracker())
	res := pe.Evaluate(PermissionRequest{
		Task: "refactor billing service", Tool: "read_file", Action: "read", Roles: []string{"developer"}, Projects: []string{"projA"},
		Resource: ResourceContext{Path: "billing/service.go", Classification: "internal", Projects: []string{"projB"}},
	})
	if res.Decision != "deny" || !res.HardDenied {
		t.Fatalf("cross-project ABAC deny expected: %+v", res)
	}
}
