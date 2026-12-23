package gateway

import "time"

// Message is the model-neutral chat message accepted by the enterprise gateway.
// Content is deliberately a string in this first contract; multimodal input is
// admitted only through a future derived-artifact contract, never as raw files.
type Message struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

type ToolSpec struct {
	Name        string                 `json:"name"`
	Description string                 `json:"description,omitempty"`
	Parameters  map[string]interface{} `json:"parameters,omitempty"`
}

type ChatRequest struct {
	Provider    string       `json:"provider,omitempty"`
	Model       string       `json:"model,omitempty"`
	SessionID   string       `json:"session_id" binding:"required,max=256"`
	AgentID     string       `json:"agent_id,omitempty,max=128"`
	Messages    []Message    `json:"messages" binding:"required,min=1,max=64"`
	Tools       []ToolSpec   `json:"tools,omitempty"`
	MaxTokens   int          `json:"max_tokens,omitempty"`
	Temperature *float64     `json:"temperature,omitempty"`
}

type ChatResponse struct {
	Success            bool             `json:"success"`
	TraceID            string           `json:"trace_id"`
	Decision           string           `json:"decision"`
	Provider           string           `json:"provider"`
	Model              string           `json:"model"`
	Content            string           `json:"content,omitempty"`
	Redacted           bool             `json:"redacted"`
	SensitiveTypes     []string         `json:"sensitive_types,omitempty"`
	Threats            []ThreatEvidence `json:"threats,omitempty"`
	ToolCalls          []ToolCall       `json:"tool_calls,omitempty"`
	ToolApprovalNeeded bool             `json:"tool_approval_required"`
	ProviderStatus     string           `json:"provider_status"`
	LatencyMS          float64          `json:"latency_ms"`
	AuditEventHash     string           `json:"audit_event_hash,omitempty"`
	PolicyVersion      string           `json:"policy_version"`
	UpstreamRequestID  string           `json:"upstream_request_id,omitempty"`
	DegradedReason     string           `json:"degraded_reason,omitempty"`
}

type ThreatEvidence struct {
	Type           string   `json:"type"`
	Decision       string   `json:"decision"`
	Confidence     float64  `json:"confidence"`
	Evidence       []string `json:"evidence"`
	ReviewRequired bool     `json:"review_required"`
}

type ToolCall struct {
	ID               string `json:"id,omitempty"`
	Name             string `json:"name"`
	ArgumentsJSON    string `json:"arguments_json,omitempty"`
	Origin           string `json:"origin,omitempty"`
	ApprovalRequired bool   `json:"approval_required"`
	Executed         bool   `json:"executed"`
}

type ProviderStatus struct {
	Name          string   `json:"name"`
	Kind          string   `json:"kind"`
	Enabled       bool     `json:"enabled"`
	Configured    bool     `json:"configured"`
	AllowedModels []string `json:"allowed_models"`
	EndpointHost  string   `json:"endpoint_host,omitempty"`
	Reason        string   `json:"reason,omitempty"`
}

type StatusResponse struct {
	Enabled       bool             `json:"enabled"`
	PolicyVersion string           `json:"policy_version"`
	Providers     []ProviderStatus `json:"providers"`
	GeneratedAt   time.Time        `json:"generated_at"`
}
