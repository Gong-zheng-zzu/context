package auth

import "testing"

func TestIdentityScopesAreServerOwnedAndFailClosed(t *testing.T) {
	t.Setenv("AUTH_IDENTITY_SCOPES_JSON", "")
	scope, err := ResolveIdentityScope("user")
	if err != nil || scope.WorkspaceID != "workspace-user" || scope.TenantID != "tenant-user" {
		t.Fatalf("default: %#v %v", scope, err)
	}
	t.Setenv("AUTH_IDENTITY_SCOPES_JSON", `{"user":{"tenant_id":"company","workspace_id":"support"}}`)
	scope, err = ResolveIdentityScope("user")
	if err != nil || scope.WorkspaceID != "support" {
		t.Fatalf("registry: %#v %v", scope, err)
	}
	if _, err = ResolveIdentityScope("other"); err == nil {
		t.Fatal("missing membership accepted")
	}
	t.Setenv("AUTH_IDENTITY_SCOPES_JSON", `{broken`)
	if _, err = ResolveIdentityScope("user"); err == nil {
		t.Fatal("invalid registry fell back to unregistered scope")
	}
}
