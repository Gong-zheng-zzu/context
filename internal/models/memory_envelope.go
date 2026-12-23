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
	TenantID           string                 `json:"tenant_id"`
	WorkspaceID        string                 `json:"workspace_id"`
	AgentID            string                 `json:"agent_id"`
	SessionID          string                 `json:"session_id"`
	DocID              string                 `json:"doc_id"`
	ContentHash        string                 `json:"content_hash"`
	SourceType         string                 `json:"source_type"`
	CreatedAt          time.Time              `json:"created_at"`
	RetentionPolicy    string                 `json:"retention_policy,omitempty"`
	SecurityDecision   string                 `json:"security_decision"`
	Provenance         map[string]interface{} `json:"provenance,omitempty"`
	TraceID            string                 `json:"trace_id"`
	BusinessUnit       string                 `json:"business_unit,omitempty"`
	DataClassification string                 `json:"data_classification,omitempty"`
	SourceSystem       string                 `json:"source_system,omitempty"`
	AgentScope         []string               `json:"agent_scope,omitempty"`
	ApprovalTicket     string                 `json:"approval_ticket,omitempty"`
	ProvenanceChain    []ProvenanceStep       `json:"provenance_chain,omitempty"`
}

type ProvenanceStep struct {
	Step       int       `json:"step"`
	Action     string    `json:"action"`
	SourceType string    `json:"source_type,omitempty"`
	Actor      string    `json:"actor,omitempty"`
	At         time.Time `json:"at"`
}

var (
	ValidSecurityDecisions = map[string]bool{"pending": true, "allow": true, "redact": true, "quarantine": true, "block": true}
	ValidClassifications   = map[string]bool{"": true, "public": true, "internal": true, "confidential": true, "restricted": true}
)

// AppendProvenance records a derived transformation step in the provenance chain.
func (m *MemoryEnvelope) AppendProvenance(action, sourceType, actor string) {
	if m == nil {
		return
	}
	m.ProvenanceChain = append(m.ProvenanceChain, ProvenanceStep{
		Step: len(m.ProvenanceChain) + 1, Action: action, SourceType: sourceType, Actor: actor, At: time.Now().UTC(),
	})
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
	if m.SecurityDecision != "" && !ValidSecurityDecisions[m.SecurityDecision] {
		return fmt.Errorf("invalid security_decision %q (allowed: allow/redact/quarantine/block/pending)", m.SecurityDecision)
	}
	if !ValidClassifications[m.DataClassification] {
		return fmt.Errorf("invalid data_classification %q", m.DataClassification)
	}
	return nil
}
