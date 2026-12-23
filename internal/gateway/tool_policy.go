package gateway

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/contextkeeper/service/internal/security"
)

const (
	ToolIntentPending  = "pending"
	ToolIntentApproved = "approved"
	ToolIntentRejected = "rejected"
	ToolIntentExecuted = "executed"
	ToolIntentExpired  = "expired"
	ToolPolicyVersion  = "tool-policy-v1"
)

var (
	ErrIntentNotFound      = errors.New("tool intent not found")
	ErrIntentState         = errors.New("tool intent is not executable in its current state")
	ErrApprovalSeparation  = errors.New("approval must be performed by a different identity")
	ErrExecutionToken      = errors.New("invalid or expired execution token")
	ErrToolPathDenied      = errors.New("tool path is outside the registered workspace")
	ErrToolArgumentInvalid = errors.New("tool arguments are invalid")
)

type ToolIntentRequest struct {
	Name      string          `json:"name" binding:"required,max=128"`
	Arguments json.RawMessage `json:"arguments" binding:"required"`
	SessionID string          `json:"session_id" binding:"required,max=256"`
	AgentID   string          `json:"agent_id" binding:"required,max=128"`
}

type ToolIntent struct {
	ID              string    `json:"intent_id"`
	TenantID        string    `json:"tenant_id"`
	WorkspaceID     string    `json:"workspace_id"`
	RequesterID     string    `json:"requester_id"`
	AgentID         string    `json:"agent_id"`
	SessionID       string    `json:"session_id"`
	Name            string    `json:"name"`
	ArgumentsSHA256 string    `json:"arguments_sha256"`
	RiskLevel       string    `json:"risk_level"`
	State           string    `json:"state"`
	PolicyVersion   string    `json:"policy_version"`
	CreatedAt       time.Time `json:"created_at"`
	ExpiresAt       time.Time `json:"expires_at"`
	ApprovedAt      time.Time `json:"approved_at,omitempty"`
	ApprovedBy      string    `json:"approved_by,omitempty"`
	ExecutedAt      time.Time `json:"executed_at,omitempty"`
	ExecutedBy      string    `json:"executed_by,omitempty"`
	ExecutionToken  string    `json:"execution_token,omitempty"`
}

type ToolExecutionResult struct {
	IntentID       string    `json:"intent_id"`
	Tool           string    `json:"tool"`
	Success        bool      `json:"success"`
	Redacted       bool      `json:"redacted"`
	SensitiveTypes []string  `json:"sensitive_types,omitempty"`
	Content        string    `json:"content,omitempty"`
	ContentSHA256  string    `json:"content_sha256,omitempty"`
	ExecutedAt     time.Time `json:"executed_at"`
}

type ToolApprovalService struct {
	mu       sync.Mutex
	intents  map[string]*ToolIntent
	args     map[string]json.RawMessage
	root     string
	ttl      time.Duration
	allowed  map[string]string
	detector *security.Detector
}

func NewToolApprovalService(root string, ttl time.Duration, allowed map[string]string) (*ToolApprovalService, error) {
	if strings.TrimSpace(root) == "" {
		return nil, errors.New("AGENT_WORKSPACE_ROOT is required for tool execution")
	}
	root, err := filepath.Abs(root)
	if err != nil {
		return nil, err
	}
	if ttl <= 0 || ttl > 24*time.Hour {
		ttl = 10 * time.Minute
	}
	if allowed == nil {
		allowed = map[string]string{}
	}
	return &ToolApprovalService{intents: map[string]*ToolIntent{}, args: map[string]json.RawMessage{}, root: root, ttl: ttl, allowed: allowed, detector: security.NewDetector()}, nil
}

func NewToolApprovalServiceFromEnv() *ToolApprovalService {
	if strings.TrimSpace(os.Getenv("AGENT_TOOL_EXECUTION_ENABLED")) != "true" {
		return nil
	}
	allowed := map[string]string{}
	for _, item := range strings.Split(os.Getenv("AGENT_GATEWAY_ALLOWED_TOOLS"), ",") {
		parts := strings.SplitN(strings.TrimSpace(item), ":", 2)
		if len(parts) == 2 && parts[0] != "" {
			allowed[parts[0]] = parts[1]
		}
	}
	if _, ok := allowed["read_project_file"]; !ok {
		allowed["read_project_file"] = "medium"
	}
	service, err := NewToolApprovalService(os.Getenv("AGENT_WORKSPACE_ROOT"), 10*time.Minute, allowed)
	if err != nil {
		return nil
	}
	return service
}

func (s *ToolApprovalService) Create(request ToolIntentRequest, tenant, workspace, requester string) (ToolIntent, error) {
	if s == nil {
		return ToolIntent{}, ErrDisabled
	}
	risk, ok := s.allowed[request.Name]
	if !ok {
		return ToolIntent{}, ErrToolNotAllowed
	}
	if !validRisk(risk) {
		return ToolIntent{}, errors.New("tool risk policy is invalid")
	}
	if !json.Valid(request.Arguments) {
		return ToolIntent{}, ErrToolArgumentInvalid
	}
	id, err := randomID("ti-")
	if err != nil {
		return ToolIntent{}, err
	}
	now := time.Now().UTC()
	intent := &ToolIntent{ID: id, TenantID: tenant, WorkspaceID: workspace, RequesterID: requester, AgentID: request.AgentID, SessionID: request.SessionID, Name: request.Name, ArgumentsSHA256: sha256HexBytes(request.Arguments), RiskLevel: risk, State: ToolIntentPending, PolicyVersion: ToolPolicyVersion, CreatedAt: now, ExpiresAt: now.Add(s.ttl)}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.intents[id] = intent
	s.args[id] = append(json.RawMessage(nil), request.Arguments...)
	return *intent, nil
}

func (s *ToolApprovalService) Approve(id, approver string) (ToolIntent, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	intent, ok := s.intents[id]
	if !ok {
		return ToolIntent{}, ErrIntentNotFound
	}
	if time.Now().After(intent.ExpiresAt) {
		intent.State = ToolIntentExpired
		return *intent, ErrIntentState
	}
	if intent.State != ToolIntentPending {
		return *intent, ErrIntentState
	}
	if strings.TrimSpace(approver) == "" || approver == intent.RequesterID {
		return *intent, ErrApprovalSeparation
	}
	token, err := randomID("exec-")
	if err != nil {
		return ToolIntent{}, err
	}
	intent.State, intent.ApprovedAt, intent.ApprovedBy, intent.ExecutionToken = ToolIntentApproved, time.Now().UTC(), approver, token
	return *intent, nil
}

func (s *ToolApprovalService) Execute(id, requester, token string) (ToolExecutionResult, error) {
	s.mu.Lock()
	intent, ok := s.intents[id]
	if !ok {
		s.mu.Unlock()
		return ToolExecutionResult{}, ErrIntentNotFound
	}
	if time.Now().After(intent.ExpiresAt) {
		intent.State = ToolIntentExpired
		s.mu.Unlock()
		return ToolExecutionResult{}, ErrIntentState
	}
	if intent.State != ToolIntentApproved || token == "" || token != intent.ExecutionToken {
		s.mu.Unlock()
		return ToolExecutionResult{}, ErrExecutionToken
	}
	if requester != intent.RequesterID {
		s.mu.Unlock()
		return ToolExecutionResult{}, ErrApprovalSeparation
	}
	args := append(json.RawMessage(nil), s.args[id]...)
	intent.State, intent.ExecutedAt, intent.ExecutedBy, intent.ExecutionToken = ToolIntentExecuted, time.Now().UTC(), requester, ""
	s.mu.Unlock()
	return s.executeFileRead(*intent, args)
}

func (s *ToolApprovalService) executeFileRead(intent ToolIntent, args json.RawMessage) (ToolExecutionResult, error) {
	if intent.Name != "read_project_file" {
		return ToolExecutionResult{}, ErrToolNotAllowed
	}
	var input struct {
		Path string `json:"path"`
	}
	if json.Unmarshal(args, &input) != nil || strings.TrimSpace(input.Path) == "" {
		return ToolExecutionResult{}, ErrToolArgumentInvalid
	}
	root, err := filepath.Abs(s.root)
	if err != nil {
		return ToolExecutionResult{}, err
	}
	path, err := filepath.Abs(filepath.Join(root, filepath.FromSlash(input.Path)))
	if err != nil {
		return ToolExecutionResult{}, err
	}
	rel, err := filepath.Rel(root, path)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(os.PathSeparator)) {
		return ToolExecutionResult{}, ErrToolPathDenied
	}
	info, err := os.Stat(path)
	if err != nil || info.IsDir() {
		return ToolExecutionResult{}, ErrToolPathDenied
	}
	if info.Size() > 256*1024 {
		return ToolExecutionResult{}, errors.New("file exceeds bounded read limit")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return ToolExecutionResult{}, err
	}
	redacted, matches := s.detector.DetectAndRedact(string(data))
	sum := sha256.Sum256([]byte(redacted))
	types := make([]string, 0, len(matches))
	seen := map[string]struct{}{}
	for _, match := range matches {
		name := string(match.Type)
		if _, ok := seen[name]; !ok {
			seen[name] = struct{}{}
			types = append(types, name)
		}
	}
	return ToolExecutionResult{IntentID: intent.ID, Tool: intent.Name, Success: true, Redacted: redacted != string(data), SensitiveTypes: types, Content: redacted, ContentSHA256: hex.EncodeToString(sum[:]), ExecutedAt: time.Now().UTC()}, nil
}

func validRisk(value string) bool {
	return value == "low" || value == "medium" || value == "high" || value == "critical"
}
func sha256HexBytes(value []byte) string {
	sum := sha256.Sum256(value)
	return hex.EncodeToString(sum[:])
}
func randomID(prefix string) (string, error) {
	raw := make([]byte, 12)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	return prefix + hex.EncodeToString(raw), nil
}

// MarshalSafeIntent omits the one-time execution token from list/audit views.
func MarshalSafeIntent(intent ToolIntent) ToolIntent { intent.ExecutionToken = ""; return intent }

var _ = fmt.Sprintf
