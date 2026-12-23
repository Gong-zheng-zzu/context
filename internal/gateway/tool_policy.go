package gateway

import (
	"bufio"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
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
	ToolPolicyVersion  = "tool-policy-v2"
)

var (
	ErrIntentNotFound      = errors.New("tool intent not found")
	ErrIntentState         = errors.New("tool intent is not executable in its current state")
	ErrApprovalSeparation  = errors.New("approval must be performed by a different identity")
	ErrExecutionToken      = errors.New("invalid or expired execution token")
	ErrToolPathDenied      = errors.New("tool path is outside the registered workspace")
	ErrProtectedPathDenied = errors.New("path is a protected credential or key file")
	ErrToolArgumentInvalid = errors.New("tool arguments are invalid")
	ErrPolicyVersionChange = errors.New("policy version changed after approval; re-approval required")
	ErrToolTimeout         = errors.New("tool execution timed out")
)

type ToolIntentRequest struct {
	Name      string          `json:"name" binding:"required,max=128"`
	Arguments json.RawMessage `json:"arguments" binding:"required"`
	SessionID string          `json:"session_id" binding:"required,max=256"`
	AgentID   string          `json:"agent_id" binding:"required,max=128"`
}

type ToolIntent struct {
	ID                 string    `json:"intent_id"`
	TenantID           string    `json:"tenant_id"`
	WorkspaceID        string    `json:"workspace_id"`
	RequesterID        string    `json:"requester_id"`
	AgentID            string    `json:"agent_id"`
	SessionID          string    `json:"session_id"`
	Name               string    `json:"name"`
	ArgumentsSHA256    string    `json:"arguments_sha256"`
	RiskLevel          string    `json:"risk_level"`
	State              string    `json:"state"`
	ResourceScope      string    `json:"resource_scope,omitempty"`
	RequiredApprovals  int       `json:"required_approvals"`
	Approvals          []string  `json:"approvals,omitempty"`
	DeniedReason       string    `json:"denied_reason,omitempty"`
	PolicyVersion      string    `json:"policy_version"`
	CreatedAt          time.Time `json:"created_at"`
	ExpiresAt          time.Time `json:"expires_at"`
	ApprovedAt         time.Time `json:"approved_at,omitempty"`
	ApprovedBy         string    `json:"approved_by,omitempty"`
	ExecutedAt         time.Time `json:"executed_at,omitempty"`
	ExecutedBy         string    `json:"executed_by,omitempty"`
	ExecutionToken     string    `json:"execution_token,omitempty"`
}

type ToolExecutionResult struct {
	IntentID       string    `json:"intent_id"`
	Tool           string    `json:"tool"`
	Success        bool      `json:"success"`
	Redacted       bool      `json:"redacted"`
	SensitiveTypes []string  `json:"sensitive_types,omitempty"`
	Content        string    `json:"content,omitempty"`
	ContentSHA256  string    `json:"content_sha256,omitempty"`
	SandboxLevel   string    `json:"sandbox_level,omitempty"`
	ResolvedTokens int       `json:"resolved_tokens,omitempty"`
	Outcome        string    `json:"outcome"` // completed | failed | timeout | denied
	ExecutedAt     time.Time `json:"executed_at"`
}

type ToolAuditEvent struct {
	At      time.Time `json:"at"`
	Action  string    `json:"action"`
	Actor   string    `json:"actor"`
	Outcome string    `json:"outcome"`
	Detail  string    `json:"detail,omitempty"`
}

type ToolApprovalService struct {
	mu                sync.Mutex
	intents           map[string]*ToolIntent
	args              map[string]json.RawMessage
	events            map[string][]ToolAuditEvent
	root              string
	ttl               time.Duration
	execTimeout       time.Duration
	allowed           map[string]string
	detector          *security.Detector
	policyVersionFunc func() string
	allowProtected    bool
	proxy             *CredentialProxy
	sandbox           *SandboxRunner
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
	return &ToolApprovalService{
		intents: map[string]*ToolIntent{}, args: map[string]json.RawMessage{}, events: map[string][]ToolAuditEvent{},
		root: root, ttl: ttl, execTimeout: 5 * time.Second, 		allowed: allowed, detector: security.NewDetector(), sandbox: NewSandboxRunner(root),
		policyVersionFunc: func() string { return ToolPolicyVersion },
	}, nil
}

func (s *ToolApprovalService) SetPolicyVersionFunc(fn func() string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if fn != nil {
		s.policyVersionFunc = fn
	}
}

func (s *ToolApprovalService) SetExecutionTimeout(timeout time.Duration) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if timeout > 0 && timeout <= time.Minute {
		s.execTimeout = timeout
	}
}

func (s *ToolApprovalService) SetAllowProtectedPaths(allow bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.allowProtected = allow
}

func (s *ToolApprovalService) SetCredentialProxy(proxy *CredentialProxy) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.proxy = proxy
}

func (s *ToolApprovalService) SetSandbox(sandbox *SandboxRunner) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if sandbox != nil {
		s.sandbox = sandbox
	}
}

func (s *ToolApprovalService) Sandbox() *SandboxRunner {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.sandbox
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
	allowed["list_project_files"] = "low"
	allowed["search_project_text"] = "low"
	// run_sandboxed_command 默认 high → 必须双人审批。
	allowed["run_sandboxed_command"] = "high"
	service, err := NewToolApprovalService(os.Getenv("AGENT_WORKSPACE_ROOT"), 10*time.Minute, allowed)
	if err != nil {
		return nil
	}
	return service
}

func requiredApprovalsForRisk(risk string) int {
	if risk == "high" || risk == "critical" {
		return 2
	}
	return 1
}

func (s *ToolApprovalService) recordEvent(id, action, actor, outcome, detail string) {
	s.events[id] = append(s.events[id], ToolAuditEvent{At: time.Now().UTC(), Action: action, Actor: actor, Outcome: outcome, Detail: detail})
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
	intent := &ToolIntent{
		ID: id, TenantID: tenant, WorkspaceID: workspace, RequesterID: requester, AgentID: request.AgentID, SessionID: request.SessionID,
		Name: request.Name, ArgumentsSHA256: sha256HexBytes(request.Arguments), RiskLevel: risk, State: ToolIntentPending,
		ResourceScope: deriveResourceScope(request.Arguments), RequiredApprovals: requiredApprovalsForRisk(risk),
		PolicyVersion: s.policyVersionFunc(), CreatedAt: now, ExpiresAt: now.Add(s.ttl),
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.intents[id] = intent
	s.args[id] = append(json.RawMessage(nil), request.Arguments...)
	s.recordEvent(id, "create", requester, "pending", "risk="+risk)
	return *intent, nil
}

func deriveResourceScope(args json.RawMessage) string {
	var m map[string]interface{}
	if json.Unmarshal(args, &m) == nil {
		if p, ok := m["path"].(string); ok && p != "" {
			return p
		}
	}
	return "*"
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
		s.recordEvent(id, "approve", approver, "expired", "approval window expired")
		return *intent, ErrIntentState
	}
	if intent.State != ToolIntentPending {
		s.recordEvent(id, "approve", approver, "denied", "state="+intent.State)
		return *intent, ErrIntentState
	}
	if strings.TrimSpace(approver) == "" || approver == intent.RequesterID || containsString(intent.Approvals, approver) {
		s.recordEvent(id, "approve", approver, "denied", "approval separation violated")
		return *intent, ErrApprovalSeparation
	}
	intent.Approvals = append(intent.Approvals, approver)
	intent.ApprovedBy, intent.ApprovedAt = approver, time.Now().UTC()
	if len(intent.Approvals) < intent.RequiredApprovals {
		s.recordEvent(id, "approve", approver, "partial", fmt.Sprintf("%d/%d approvals", len(intent.Approvals), intent.RequiredApprovals))
		return *intent, nil
	}
	token, err := randomID("exec-")
	if err != nil {
		return ToolIntent{}, err
	}
	intent.State, intent.ExecutionToken = ToolIntentApproved, token
	s.recordEvent(id, "approve", approver, "approved", "all required approvals collected")
	return *intent, nil
}

func (s *ToolApprovalService) Reject(id, approver, reason string) (ToolIntent, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	intent, ok := s.intents[id]
	if !ok {
		return ToolIntent{}, ErrIntentNotFound
	}
	if intent.State != ToolIntentPending && intent.State != ToolIntentApproved {
		return *intent, ErrIntentState
	}
	if strings.TrimSpace(approver) == "" || approver == intent.RequesterID {
		return *intent, ErrApprovalSeparation
	}
	intent.State, intent.DeniedReason, intent.ExecutionToken = ToolIntentRejected, reason, ""
	s.recordEvent(id, "reject", approver, "rejected", reason)
	return *intent, nil
}

func (s *ToolApprovalService) List(tenant, workspace, requester string, includeAll bool) []ToolIntent {
	s.mu.Lock()
	defer s.mu.Unlock()
	result := []ToolIntent{}
	for _, intent := range s.intents {
		if tenant != "" && intent.TenantID != tenant {
			continue
		}
		if workspace != "" && intent.WorkspaceID != workspace {
			continue
		}
		if !includeAll && intent.RequesterID != requester {
			continue
		}
		result = append(result, MarshalSafeIntent(*intent))
	}
	sort.Slice(result, func(i, j int) bool { return result[i].CreatedAt.After(result[j].CreatedAt) })
	return result
}

func (s *ToolApprovalService) Audit(id string) ([]ToolAuditEvent, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	events, ok := s.events[id]
	if !ok {
		return nil, false
	}
	return append([]ToolAuditEvent(nil), events...), true
}

// Get returns a safe copy of the intent for authorization checks in handlers.
func (s *ToolApprovalService) Get(id string) (ToolIntent, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	intent, ok := s.intents[id]
	if !ok {
		return ToolIntent{}, false
	}
	return MarshalSafeIntent(*intent), true
}

func (s *ToolApprovalService) Execute(id, requester, token string) (ToolExecutionResult, error) {
	return s.ExecuteContext(context.Background(), id, requester, token)
}

// ExecuteContext performs final pre-execution authorization, executes one
// whitelisted tool under a timeout, and audits every outcome (including denials,
// failures and timeouts).
func (s *ToolApprovalService) ExecuteContext(ctx context.Context, id, requester, token string) (ToolExecutionResult, error) {
	s.mu.Lock()
	intent, ok := s.intents[id]
	if !ok {
		s.recordEvent(id, "execute", requester, "denied", "intent_not_found")
		s.mu.Unlock()
		return ToolExecutionResult{IntentID: id, Outcome: "denied"}, ErrIntentNotFound
	}
	deny := func(err error, outcome string) (ToolExecutionResult, error) {
		s.recordEvent(id, "execute", requester, outcome, errorString(err))
		result := ToolExecutionResult{IntentID: id, Tool: intent.Name, Outcome: outcome, ExecutedAt: time.Now().UTC()}
		return result, err
	}
	if time.Now().After(intent.ExpiresAt) {
		intent.State = ToolIntentExpired
		res, err := deny(ErrIntentState, "denied")
		s.mu.Unlock()
		return res, err
	}
	if intent.State != ToolIntentApproved || token == "" || token != intent.ExecutionToken {
		res, err := deny(ErrExecutionToken, "denied")
		s.mu.Unlock()
		return res, err
	}
	if requester != intent.RequesterID {
		res, err := deny(ErrApprovalSeparation, "denied")
		s.mu.Unlock()
		return res, err
	}
	if current := s.policyVersionFunc(); current != intent.PolicyVersion {
		intent.State = ToolIntentPending
		intent.Approvals = nil
		intent.ExecutionToken = ""
		res, err := deny(ErrPolicyVersionChange, "denied")
		s.mu.Unlock()
		return res, err
	}
	args := append(json.RawMessage(nil), s.args[id]...)
	allowProtected := s.allowProtected
	proxy := s.proxy
	sessionID := intent.SessionID
	execTimeout := s.execTimeout
	// Burn the one-time token before running so concurrent callers cannot reuse it.
	intent.State, intent.ExecutedAt, intent.ExecutedBy, intent.ExecutionToken = ToolIntentExecuted, time.Now().UTC(), requester, ""
	intentName := intent.Name
	s.mu.Unlock()

	execCtx, cancel := context.WithTimeout(ctx, execTimeout)
	defer cancel()

	resolvedTokens := 0
	if proxy != nil {
		if raw, n := proxy.ResolveForExecution(sessionID, string(args)); n > 0 && json.Valid([]byte(raw)) {
			args = json.RawMessage(raw)
			resolvedTokens = n
		}
	}
	result, execErr := s.executeTool(execCtx, intentName, args, allowProtected)
	if execErr == nil && execCtx.Err() != nil {
		execErr = ErrToolTimeout
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	outcome := outcomeFor(execErr, result)
	s.recordEvent(id, "execute", requester, outcome, errorString(execErr))
	result.IntentID = id
	result.Tool = intentName
	result.Outcome = outcome
	result.ExecutedAt = time.Now().UTC()
	result.ResolvedTokens = resolvedTokens
	return result, execErr
}

func outcomeFor(err error, result ToolExecutionResult) string {
	if err == nil {
		return "completed"
	}
	if errors.Is(err, ErrToolTimeout) || errors.Is(err, context.DeadlineExceeded) {
		return "timeout"
	}
	if errors.Is(err, ErrToolPathDenied) || errors.Is(err, ErrProtectedPathDenied) || errors.Is(err, ErrToolNotAllowed) || errors.Is(err, ErrToolArgumentInvalid) {
		return "denied"
	}
	_ = result
	return "failed"
}

func errorString(err error) string {
	if err == nil {
		return ""
	}
	return err.Error()
}

func (s *ToolApprovalService) executeTool(ctx context.Context, name string, args json.RawMessage, allowProtected bool) (ToolExecutionResult, error) {
	switch name {
	case "read_project_file":
		return s.executeFileRead(ctx, name, args, allowProtected)
	case "list_project_files":
		return s.executeListFiles(ctx, name, args)
	case "search_project_text":
		return s.executeSearchText(ctx, name, args, allowProtected)
	case "run_sandboxed_command":
		return s.executeSandboxCommand(ctx, name, args)
	default:
		return ToolExecutionResult{}, ErrToolNotAllowed
	}
}

func (s *ToolApprovalService) executeSandboxCommand(ctx context.Context, name string, args json.RawMessage) (ToolExecutionResult, error) {
	var req SandboxRequest
	if err := json.Unmarshal(args, &req); err != nil || len(req.Argv) == 0 {
		return ToolExecutionResult{}, ErrToolArgumentInvalid
	}
	sandbox := s.Sandbox()
	if sandbox == nil {
		return ToolExecutionResult{}, errors.New("sandbox is not initialized")
	}
	res, err := sandbox.Run(ctx, req)
	if err != nil {
		return ToolExecutionResult{Success: false, Content: err.Error()}, err
	}
	return ToolExecutionResult{
		Success: res.Success, Content: sandboxOutputString(res),
		ContentSHA256: sha256Hex(sandboxOutputString(res)), SandboxLevel: res.SandboxLevel,
	}, nil
}

func (s *ToolApprovalService) resolveWorkspacePath(rel, rootArg string, allowProtected bool) (string, error) {
	if strings.TrimSpace(rel) == "" {
		rel = "."
	}
	root, err := filepath.Abs(s.root)
	if err != nil {
		return "", err
	}
	_ = rootArg
	candidate := filepath.Join(root, filepath.FromSlash(rel))
	abs, err := filepath.Abs(candidate)
	if err != nil {
		return "", err
	}
	relToRoot, err := filepath.Rel(root, abs)
	if err != nil || relToRoot == ".." || strings.HasPrefix(relToRoot, ".."+string(os.PathSeparator)) {
		return "", ErrToolPathDenied
	}
	resolved, err := filepath.EvalSymlinks(abs)
	if err == nil {
		relResolved, relErr := filepath.Rel(root, resolved)
		if relErr != nil || relResolved == ".." || strings.HasPrefix(relResolved, ".."+string(os.PathSeparator)) {
			return "", ErrToolPathDenied
		}
	}
	if !allowProtected && isProtectedPath(abs) {
		return "", ErrProtectedPathDenied
	}
	return abs, nil
}

func isProtectedPath(path string) bool {
	base := strings.ToLower(filepath.Base(path))
	if base == ".env" || strings.HasPrefix(base, ".env.") || base == "id_rsa" || base == "id_ed25519" || base == "credentials" {
		return true
	}
	ext := strings.ToLower(filepath.Ext(base))
	return ext == ".pem" || ext == ".key" || ext == ".pfx"
}

func (s *ToolApprovalService) executeFileRead(ctx context.Context, name string, args json.RawMessage, allowProtected bool) (ToolExecutionResult, error) {
	if err := ctx.Err(); err != nil {
		return ToolExecutionResult{}, ErrToolTimeout
	}
	var input struct {
		Path string `json:"path"`
	}
	if json.Unmarshal(args, &input) != nil || strings.TrimSpace(input.Path) == "" {
		return ToolExecutionResult{}, ErrToolArgumentInvalid
	}
	path, err := s.resolveWorkspacePath(input.Path, "", allowProtected)
	if err != nil {
		return ToolExecutionResult{}, err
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
	return s.redactedResult(data), nil
}

func (s *ToolApprovalService) executeListFiles(ctx context.Context, name string, args json.RawMessage) (ToolExecutionResult, error) {
	input := struct {
		Path       string `json:"path"`
		MaxEntries int    `json:"max_entries"`
	}{Path: ".", MaxEntries: 200}
	_ = json.Unmarshal(args, &input)
	if input.MaxEntries <= 0 || input.MaxEntries > 500 {
		input.MaxEntries = 200
	}
	rootPath, err := s.resolveWorkspacePath(input.Path, "", true)
	if err != nil {
		return ToolExecutionResult{}, err
	}
	workspaceRoot, _ := filepath.Abs(s.root)
	entries := []string{}
	count := 0
	err = filepath.WalkDir(rootPath, func(p string, d os.DirEntry, walkErr error) error {
		if walkErr != nil {
			return nil
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if d.IsDir() && d.Name() == ".git" {
			return filepath.SkipDir
		}
		if d.IsDir() {
			return nil
		}
		rel, relErr := filepath.Rel(workspaceRoot, p)
		if relErr == nil {
			entries = append(entries, filepath.ToSlash(rel))
			count++
		}
		if count >= input.MaxEntries {
			return errors.New("entry limit reached")
		}
		return nil
	})
	// "entry limit reached" is a bounded truncation, not a failure.
	if err != nil && err.Error() != "entry limit reached" && !errors.Is(err, context.DeadlineExceeded) {
		return ToolExecutionResult{}, err
	}
	return s.redactedResult([]byte(strings.Join(entries, "\n"))), nil
}

func (s *ToolApprovalService) executeSearchText(ctx context.Context, name string, args json.RawMessage, allowProtected bool) (ToolExecutionResult, error) {
	input := struct {
		Query      string `json:"query"`
		Path       string `json:"path"`
		MaxResults int    `json:"max_results"`
	}{Path: ".", MaxResults: 50}
	if err := json.Unmarshal(args, &input); err != nil || strings.TrimSpace(input.Query) == "" {
		return ToolExecutionResult{}, ErrToolArgumentInvalid
	}
	if input.MaxResults <= 0 || input.MaxResults > 200 {
		input.MaxResults = 50
	}
	start, err := s.resolveWorkspacePath(input.Path, "", allowProtected)
	if err != nil {
		return ToolExecutionResult{}, err
	}
	workspaceRoot, _ := filepath.Abs(s.root)
	lines := []string{}
	scanned := 0
	walkErr := filepath.WalkDir(start, func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if d.IsDir() {
			if d.Name() == ".git" || d.Name() == "node_modules" {
				return filepath.SkipDir
			}
			return nil
		}
		if scanned >= 2000 || len(lines) >= input.MaxResults {
			return errors.New("scan limit reached")
		}
		if !allowProtected && isProtectedPath(p) {
			return nil
		}
		info, statErr := d.Info()
		if statErr != nil || info.Size() > 256*1024 {
			return nil
		}
		scanned++
		data, readErr := os.ReadFile(p)
		if readErr != nil {
			return nil
		}
		rel, _ := filepath.Rel(workspaceRoot, p)
		scanner := bufio.NewScanner(strings.NewReader(string(data)))
		lineNo := 0
		for scanner.Scan() {
			lineNo++
			if strings.Contains(scanner.Text(), input.Query) {
				lines = append(lines, fmt.Sprintf("%s:%d:%s", filepath.ToSlash(rel), lineNo, strings.TrimSpace(scanner.Text())))
				if len(lines) >= input.MaxResults {
					break
				}
			}
		}
		return nil
	})
	if walkErr != nil && walkErr.Error() != "scan limit reached" && !errors.Is(walkErr, context.DeadlineExceeded) {
		return ToolExecutionResult{}, walkErr
	}
	return s.redactedResult([]byte(strings.Join(lines, "\n"))), nil
}

func (s *ToolApprovalService) redactedResult(data []byte) ToolExecutionResult {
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
	return ToolExecutionResult{Success: true, Redacted: redacted != string(data), SensitiveTypes: types, Content: redacted, ContentSHA256: hex.EncodeToString(sum[:])}
}

func containsString(items []string, value string) bool {
	for _, item := range items {
		if item == value {
			return true
		}
	}
	return false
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
