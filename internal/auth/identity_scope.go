package auth

import (
	"encoding/json"
	"errors"
	"os"
	"strings"
)

type IdentityScope struct {
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
}

// ResolveIdentityScope is called only after credential verification. Login
// request workspace fields are hints, not membership grants. Existing demo
// accounts default to a private user workspace; shared membership is explicit.
func ResolveIdentityScope(user string) (IdentityScope, error) {
	if strings.TrimSpace(user) == "" {
		return IdentityScope{}, errors.New("missing authenticated identity")
	}
	raw := strings.TrimSpace(os.Getenv("AUTH_IDENTITY_SCOPES_JSON"))
	if raw == "" {
		return IdentityScope{TenantID: "tenant-" + user, WorkspaceID: "workspace-" + user}, nil
	}
	var scopes map[string]IdentityScope
	if err := json.Unmarshal([]byte(raw), &scopes); err != nil {
		return IdentityScope{}, errors.New("identity scopes are not configured correctly")
	}
	scope, ok := scopes[user]
	if !ok || strings.TrimSpace(scope.TenantID) == "" || strings.TrimSpace(scope.WorkspaceID) == "" {
		return IdentityScope{}, errors.New("identity has no configured workspace membership")
	}
	return scope, nil
}
