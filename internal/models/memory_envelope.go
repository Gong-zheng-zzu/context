package models

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"strings"
	"time"

	"github.com/google/uuid"
)

// MemoryEnvelope is the tenant-scoped contract used by the generic Agent
// memory pipeline. Scope fields are populated by the server from JWT claims;
// callers may provide content metadata, but cannot choose an owner scope.
type MemoryEnvelope struct {
	TenantID         string                 `json:"tenant_id"`
	WorkspaceID      string                 `json:"workspace_id"`
	AgentID          string                 `json:"agent_id"`
	SessionID        string                 `json:"session_id"`
	DocID            string                 `json:"doc_id"`
	ContentHash      string                 `json:"content_hash"`
	SourceType       string                 `json:"source_type"`
	CreatedAt        time.Time              `json:"created_at"`
	RetentionPolicy  string                 `json:"retention_policy,omitempty"`
	SecurityDecision string                 `json:"security_decision"`
	Provenance       map[string]interface{} `json:"provenance,omitempty"`
	TraceID          string                 `json:"trace_id"`
}

func NewMemoryEnvelope(tenantID, workspaceID, agentID, sessionID, docID, content, sourceType, retention, traceID string, provenance map[string]interface{}) MemoryEnvelope {
	if strings.TrimSpace(docID) == "" {
		docID = "mem-" + uuid.NewString()
	}
	if strings.TrimSpace(sourceType) == "" {
		sourceType = "agent_text"
	}
	hash := sha256.Sum256([]byte(content))
	return MemoryEnvelope{
		TenantID: tenantID, WorkspaceID: workspaceID, AgentID: agentID,
		SessionID: sessionID, DocID: docID,
		ContentHash: hex.EncodeToString(hash[:]), SourceType: sourceType,
		CreatedAt: time.Now().UTC(), RetentionPolicy: retention,
		SecurityDecision: "pending", Provenance: provenance, TraceID: traceID,
	}
}

func (m MemoryEnvelope) Validate() error {
	if strings.TrimSpace(m.TenantID) == "" || strings.TrimSpace(m.WorkspaceID) == "" {
		return fmt.Errorf("tenant_id and workspace_id are required")
	}
	if strings.TrimSpace(m.SessionID) == "" || strings.TrimSpace(m.DocID) == "" {
		return fmt.Errorf("session_id and doc_id are required")
	}
	if len(m.ContentHash) != 64 {
		return fmt.Errorf("content_hash must be sha256")
	}
	return nil
}
