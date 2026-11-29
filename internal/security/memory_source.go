package security

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"strings"
)

const MemorySourcePolicyVersion = "memory-source-policy-v1"

// Registry configuration belongs to the server administrator, not to a memory
// request or user-editable document. Registered means attributable, not safe.
type MemorySourceRegistration struct {
	ID          string `json:"id"`
	TokenSHA256 string `json:"token_sha256"`
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
	UserID      string `json:"user_id"`
	AgentID     string `json:"agent_id"`
	SourceType  string `json:"source_type"`
}
type MemorySourceRegistry struct {
	Sources []MemorySourceRegistration `json:"sources"`
}
type MemorySourceIdentity struct {
	ID            string `json:"id"`
	SourceType    string `json:"source_type"`
	AgentID       string `json:"agent_id"`
	Trust         string `json:"trust"`
	PolicyVersion string `json:"policy_version"`
}

func LoadMemorySourceRegistry(path string) (*MemorySourceRegistry, error) {
	r := &MemorySourceRegistry{}
	if strings.TrimSpace(path) == "" {
		return r, nil
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	if err = json.Unmarshal(b, r); err != nil {
		return nil, errors.New("invalid memory source registry JSON")
	}
	seen := map[string]bool{}
	for _, s := range r.Sources {
		hash, e := hex.DecodeString(s.TokenSHA256)
		validType := s.SourceType == "conversation" || s.SourceType == "document" || s.SourceType == "tool_result" || s.SourceType == "multimodal_derived"
		if seen[s.ID] || s.ID == "" || s.TenantID == "" || s.WorkspaceID == "" || s.UserID == "" || s.AgentID == "" || e != nil || len(hash) != 32 || !validType {
			return nil, errors.New("invalid memory source registration")
		}
		seen[s.ID] = true
	}
	return r, nil
}
func (r *MemorySourceRegistry) Resolve(id, token, tenant, workspace, user, hint string) (MemorySourceIdentity, error) {
	if id == "" && token == "" {
		return MemorySourceIdentity{ID: "unregistered", SourceType: "document", AgentID: "agent-" + user, Trust: "unregistered_untrusted", PolicyVersion: MemorySourcePolicyVersion}, nil
	}
	sum := sha256.Sum256([]byte(token))
	if r != nil {
		for _, s := range r.Sources {
			expected, err := hex.DecodeString(s.TokenSHA256)
			if s.ID == id && err == nil && token != "" && subtle.ConstantTimeCompare(expected, sum[:]) == 1 && s.TenantID == tenant && s.WorkspaceID == workspace && s.UserID == user {
				return MemorySourceIdentity{ID: s.ID, SourceType: s.SourceType, AgentID: s.AgentID, Trust: "registered_untrusted", PolicyVersion: MemorySourcePolicyVersion}, nil
			}
		}
	}
	return MemorySourceIdentity{}, errors.New("source identity is not authorized for authenticated scope")
}
