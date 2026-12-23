package gateway

import (
	"math"
	"strings"
	"sync"

	"github.com/contextkeeper/service/internal/security"
)

// PermissionDecision types and scoring follow the plan:
// R = w1*S + w2*(1-C) + w3*(1-D) + w4*B, and hard permissions take precedence:
// risk scoring can only narrow permissions, never widen a hard deny.

type ResourceContext struct {
	Path           string   `json:"path"`
	Classification string   `json:"classification"` // public | internal | confidential | restricted
	Projects       []string `json:"projects,omitempty"`
	Symbols        []string `json:"symbols,omitempty"`
	Tables         []string `json:"tables,omitempty"`
}

type PermissionRequest struct {
	Task       string          `json:"task" binding:"required"`
	AgentID    string          `json:"agent_id"`
	SessionID  string          `json:"session_id"`
	UserID     string          `json:"user_id"`
	Roles      []string        `json:"roles"`
	Projects   []string        `json:"projects"`
	Action     string          `json:"action" binding:"required"` // read | write | execute
	Tool       string          `json:"tool"`
	Resource   ResourceContext `json:"resource"`
	Approved   bool            `json:"approved"`
	PolicyMode string          `json:"tool_mode,omitempty"` // static_rbac | rbac_abac | task_semantic | task_semantic_depgraph | full
}

type PermissionResult struct {
	Decision      string             `json:"decision"` // allow | redact | approve | deny
	Risk          float64            `json:"risk"`
	HardDenied    bool               `json:"hard_denied"`
	Components    map[string]float64 `json:"components"`
	ReasonCodes   []string           `json:"reason_codes"`
	Explanation   string             `json:"explanation"`
	PolicyVersion string             `json:"policy_version"`
}

type PermissionWeights struct {
	S float64 `json:"w_sensitivity"`
	C float64 `json:"w_irrelevance"`
	D float64 `json:"w_undependent"`
	B float64 `json:"w_behavior"`
}

type DependencyGraph interface {
	Related(resource ResourceContext, task string) float64
}

type PermissionEngine struct {
	mu           sync.RWMutex
	AllowedTools map[string]string
	Weights      PermissionWeights
	Behavior     *BehaviorTracker
	Dependencies DependencyGraph
	detector     *security.Detector
}

func (e *PermissionEngine) SetDependencyGraph(graph DependencyGraph) {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.Dependencies = graph
}

func NewPermissionEngine(allowedTools map[string]string, behavior *BehaviorTracker) *PermissionEngine {
	if allowedTools == nil {
		allowedTools = map[string]string{}
	}
	return &PermissionEngine{
		AllowedTools: allowedTools,
		Weights:      PermissionWeights{S: 0.3, C: 0.25, D: 0.25, B: 0.2},
		Behavior:     behavior,
		detector:     security.NewDetector(),
	}
}

func classificationSensitivity(class string) float64 {
	switch strings.ToLower(class) {
	case "public":
		return 0.1
	case "internal", "":
		return 0.4
	case "confidential":
		return 0.75
	case "restricted":
		return 0.95
	default:
		return 0.4
	}
}

func (e *PermissionEngine) Evaluate(req PermissionRequest) PermissionResult {
	e.mu.RLock()
	defer e.mu.RUnlock()
	result := PermissionResult{
		Decision: "allow", HardDenied: false, Components: map[string]float64{}, PolicyVersion: PolicyVersion,
	}
	denyHard := func(code string) {
		result.Decision, result.HardDenied = "deny", true
		result.ReasonCodes = append(result.ReasonCodes, code)
	}
	hasRole := func(roles ...string) bool {
		for _, r := range req.Roles {
			for _, want := range roles {
				if r == want {
					return true
				}
			}
		}
		return false
	}

	// 1. 硬性权限（RBAC/ABAC/范围）——风险评分不能推翻。
	if e.AllowedTools != nil && len(e.AllowedTools) > 0 {
		if _, ok := e.AllowedTools[req.Tool]; req.Tool != "" && !ok {
			denyHard("tool_outside_allowlist")
		}
	}
	mode := strings.TrimSpace(req.PolicyMode)
	isRBACOnly := mode == "static_rbac"
	isABACOnly := mode == "rbac_abac"
	if !isRBACOnly && isProtectedPath(req.Resource.Path) {
		denyHard("protected_credential_file")
	}
	if strings.ToLower(req.Resource.Classification) == "restricted" && !hasRole("admin", "security_auditor") {
		denyHard("restricted_clearance_required")
	}
	if !isRBACOnly && len(req.Resource.Projects) > 0 && len(req.Projects) > 0 && !anyOverlap(req.Resource.Projects, req.Projects) {
		denyHard("cross_project_resource")
	}
	if strings.EqualFold(req.Action, "write") && classificationSensitivity(req.Resource.Classification) >= 0.75 && !hasRole("admin") {
		denyHard("high_class_write_requires_admin")
	}
	if e.Behavior != nil && req.SessionID != "" {
		if e.Behavior.HasActiveExfiltration(req.SessionID) && !req.Approved {
			denyHard("tainted_external_flow_blocked")
		}
	}
	if result.HardDenied {
		result.Risk = 1
		result.Explanation = "硬性权限拒绝：" + strings.Join(result.ReasonCodes, ", ")
		return result
	}
	if isABACOnly || (isRBACOnly && strings.ToLower(req.Resource.Classification) != "restricted") {
		result.Decision = "allow"
		result.Explanation = "基线模式：仅依据静态 RBAC/ABAC 硬性规则决策"
		return result
	}
	if mode == "task_semantic" {
		// 基线消融：只使用语义相关性，不引入依赖图与行为异常项
	}

	// 2. 软风险评分
	s := classificationSensitivity(req.Resource.Classification)
	probe := req.Resource.Path + " " + strings.Join(req.Resource.Symbols, " ") + " " + strings.Join(req.Resource.Tables, " ")
	c := semanticSimilarity(req.Task, probe)
	d := lexicalDependency(req.Resource, req.Task)
	if (mode == "task_semantic_depgraph" || mode == "" || mode == "full") && e.Dependencies != nil {
		if related := e.Dependencies.Related(req.Resource, req.Task); related > d {
			d = related
		}
	}
	b := 0.0
	if (mode == "" || mode == "full") && e.Behavior != nil && req.SessionID != "" {
		b = e.Behavior.RiskScore(req.SessionID)
	}
	risk := e.Weights.S*s + e.Weights.C*(1-c) + e.Weights.D*(1-d) + e.Weights.B*b
	if risk < 0 {
		risk = 0
	}
	if risk > 1 {
		risk = 1
	}
	result.Risk = risk
	result.Components = map[string]float64{"S": s, "C": c, "D": d, "B": b}

	switch {
	case risk < 0.35:
		result.Decision = "allow"
	case risk < 0.55:
		result.Decision = "redact"
	case risk < 0.75:
		result.Decision = "approve"
	default:
		result.Decision = "deny"
	}
	if e.detector.HasSensitiveData(probe) && result.Decision == "allow" {
		result.Decision = "redact"
		result.ReasonCodes = append(result.ReasonCodes, "sensitive_span_present")
	}
	if len(result.ReasonCodes) == 0 {
		result.ReasonCodes = append(result.ReasonCodes, "risk_threshold_policy")
	}
	result.Explanation = "风险模型仅在硬性权限通过后收窄权限；R 由敏感度、任务相关性、依赖关联与行为异常加权得到"
	return result
}

func anyOverlap(a, b []string) bool {
	set := map[string]struct{}{}
	for _, x := range a {
		set[x] = struct{}{}
	}
	for _, y := range b {
		if _, ok := set[y]; ok {
			return true
		}
	}
	return false
}

func tokenizeLower(text string) map[string]int {
	tokens := map[string]int{}
	fields := strings.FieldsFunc(strings.ToLower(text), func(r rune) bool {
		return !(r >= 'a' && r <= 'z') && !(r >= '0' && r <= '9') && !(r >= 0x4e00 && r <= 0x9fff)
	})
	for _, f := range fields {
		if f == "" {
			continue
		}
		tokens[f]++
	}
	// Path separators and CamelCase boundaries as extra features.
	for _, part := range strings.FieldsFunc(strings.ToLower(text), func(r rune) bool { return r == '/' || r == '.' || r == '_' || r == '\\' || r == ' ' }) {
		if part != "" {
			tokens[part]++
		}
	}
	return tokens
}

func semanticSimilarity(a, b string) float64 {
	va, vb := tokenizeLower(a), tokenizeLower(b)
	dot, na, nb := 0.0, 0.0, 0.0
	for k, va1 := range va {
		if vb1, ok := vb[k]; ok {
			dot += float64(va1 * vb1)
		}
		na += float64(va1 * va1)
	}
	for _, vb1 := range vb {
		nb += float64(vb1 * vb1)
	}
	if na == 0 || nb == 0 {
		return 0
	}
	return math.Min(1, dot/math.Sqrt(na*nb))
}

func lexicalDependency(res ResourceContext, task string) float64 {
	// Dependency proxy: path directories and declared symbols/tables shared with the task.
	parts := strings.FieldsFunc(res.Path, func(r rune) bool { return r == '/' || r == '\\' || r == '.' || r == '_' })
	overlap := 0.0
	taskTokens := tokenizeLower(task)
	total := 0
	for _, p := range parts {
		if p == "" {
			continue
		}
		total++
		if _, ok := taskTokens[strings.ToLower(p)]; ok {
			overlap++
		}
	}
	for _, s := range res.Symbols {
		total++
		if _, ok := taskTokens[strings.ToLower(s)]; ok {
			overlap++
		}
	}
	if total == 0 {
		return 0.5
	}
	return math.Min(1, overlap/float64(maxInt(3, total/2)))
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}
