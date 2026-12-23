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

func TestPermissionPolicyModeBaselines(t *testing.T) {
	pe := NewPermissionEngine(nil, NewBehaviorTracker())
	full := pe.Evaluate(PermissionRequest{Task: "read env", Tool: "read_file", Action: "read", PolicyMode: "full", Resource: ResourceContext{Path: ".env", Classification: "internal"}})
	rbac := pe.Evaluate(PermissionRequest{Task: "read env", Tool: "read_file", Action: "read", PolicyMode: "static_rbac", Resource: ResourceContext{Path: ".env", Classification: "internal"}})
	if !full.HardDenied || full.Decision != "deny" {
		t.Fatalf("full mode must hard-deny .env: %+v", full)
	}
	if rbac.HardDenied || rbac.Decision != "allow" {
		t.Fatalf("static_rbac baseline must not apply extended protected-path rule: %+v", rbac)
	}

	behavior := NewBehaviorTracker()
	behavior.RecordEvent(BehaviorEvent{SessionID: "sb", Kind: "denied_attempt"})
	behavior.RecordEvent(BehaviorEvent{SessionID: "sb", Kind: "denied_attempt"})
	peB := NewPermissionEngine(nil, behavior)
	bTS := peB.Evaluate(PermissionRequest{Task: "read notes", Tool: "read_file", Action: "read", SessionID: "sb", PolicyMode: "task_semantic", Resource: ResourceContext{Path: "docs/a.txt", Classification: "public"}})
	bFull := peB.Evaluate(PermissionRequest{Task: "read notes", Tool: "read_file", Action: "read", SessionID: "sb", PolicyMode: "full", Resource: ResourceContext{Path: "docs/a.txt", Classification: "public"}})
	if bTS.Components["B"] != 0 || bFull.Components["B"] <= 0 {
		t.Fatalf("behavior risk B must only be included in full mode: ts=%v full=%v", bTS.Components, bFull.Components)
	}
}
