package api

import (
	"net/http"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/contextkeeper/service/internal/middleware"
	"github.com/gin-gonic/gin"
)

var traceIDPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{8,64}$`)

// TraceEvidence is the redacted, server-owned view used by the black-box
// page. It intentionally contains no request text, model prompts, JWTs, or
// credentials. The store is bounded because it is an evidence display cache,
// not the source of record for compliance logs.
type TraceEvidence struct {
	TraceID     string                 `json:"trace_id"`
	UserID      string                 `json:"-"`
	Stage       string                 `json:"stage"`
	Status      string                 `json:"status"`
	StartedAt   time.Time              `json:"started_at"`
	CompletedAt time.Time              `json:"completed_at"`
	LatencyMS   int64                  `json:"latency_ms"`
	Evidence    map[string]interface{} `json:"evidence"`
}

type traceEvidenceCache struct {
	mu      sync.RWMutex
	entries map[string]TraceEvidence
}

const maxTraceEvidenceEntries = 512

var competitionTraceEvidence = &traceEvidenceCache{entries: make(map[string]TraceEvidence)}

var traceSensitiveKeys = map[string]struct{}{
	"content": {}, "content_text": {}, "evidence": {}, "evidence_text": {},
	"original_text": {}, "source_text": {}, "raw": {}, "prompt": {},
	"token": {}, "jwt": {}, "password": {}, "secret": {}, "api_key": {},
	"user_id": {}, "session_id": {}, "authorization": {}, "credential": {},
}

func redactTraceEvidence(value interface{}) interface{} {
	switch typed := value.(type) {
	case map[string]interface{}:
		clean := make(map[string]interface{}, len(typed))
		for key, item := range typed {
			if _, blocked := traceSensitiveKeys[strings.ToLower(strings.TrimSpace(key))]; blocked {
				continue
			}
			clean[key] = redactTraceEvidence(item)
		}
		return clean
	case []interface{}:
		clean := make([]interface{}, 0, len(typed))
		for _, item := range typed {
			clean = append(clean, redactTraceEvidence(item))
		}
		return clean
	default:
		return value
	}
}

func rememberTraceEvidence(c *gin.Context, stage, status string, started, completed time.Time, evidence map[string]interface{}) {
	if c == nil {
		return
	}
	traceID := competitionTraceID(c)
	if !traceIDPattern.MatchString(traceID) {
		return
	}
	userID, _ := c.Get("user_id")
	owner, _ := userID.(string)
	redacted, _ := redactTraceEvidence(evidence).(map[string]interface{})
	entry := TraceEvidence{TraceID: traceID, UserID: owner, Stage: stage, Status: status, StartedAt: started.UTC(), CompletedAt: completed.UTC(), Evidence: redacted}
	entry.LatencyMS = completed.Sub(started).Milliseconds()
	if entry.LatencyMS < 0 {
		entry.LatencyMS = 0
	}
	competitionTraceEvidence.mu.Lock()
	if len(competitionTraceEvidence.entries) >= maxTraceEvidenceEntries {
		keys := make([]string, 0, len(competitionTraceEvidence.entries))
		for key := range competitionTraceEvidence.entries {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		delete(competitionTraceEvidence.entries, keys[0])
	}
	competitionTraceEvidence.entries[traceID] = entry
	competitionTraceEvidence.mu.Unlock()
}

func (h *Handler) RegisterAuditTraceRoutes(group *gin.RouterGroup) {
	group.GET("/v1/audit/traces/:trace_id", h.HandleAuditTrace)
	group.GET("/v1/audit/verify", h.HandleAuditChainVerify)
}

// auditOperatorAuthorized 判定当前调用方是否有权读取审计证据。
//
// 三重角色之外保留评测账号通道：因果复核、模型卸载两处已经这么做，审计校验
// 若不加同一条通道，演示账号会出现「能打开黑匣子页、点校验却 403」的割裂。
// 权限判定仍以角色为主，评测账号只是环境变量显式声明的例外。
func auditOperatorAuthorized(c *gin.Context) bool {
	role, _ := middleware.GetRole(c)
	switch strings.ToLower(strings.TrimSpace(role)) {
	case "evaluator", "admin", "security_auditor", "evaluation":
		return true
	}
	userID, _ := middleware.GetUserID(c)
	evaluationID := evaluationUserID()
	return userID != "" && evaluationID != "" && userID == evaluationID
}

// HandleAuditChainVerify is restricted to operational/evaluation roles. It
// validates the durable application hash chain and never returns its file
// contents.
func (h *Handler) HandleAuditChainVerify(c *gin.Context) {
	if !auditOperatorAuthorized(c) {
		writeCompetitionError(c, http.StatusForbidden, "audit_verify", "evaluator, admin or security_auditor role is required")
		return
	}
	if h == nil || h.auditChain == nil {
		writeCompetitionUnavailable(c, "audit_verify", "durable audit chain is not configured")
		return
	}
	summary, err := h.auditChain.VerifySummary()
	if err != nil {
		// 校验失败要带上行号级原因：只回一句 "failed" 无法判断是链断了还是文件坏了。
		writeCompetitionError(c, http.StatusConflict, "audit_verify", "audit chain verification failed: "+err.Error())
		return
	}
	payload := gin.H{
		"entries":    summary.Entries,
		"head_hash":  summary.HeadHash,
		"algorithm":  "sha256(previous_hash || payload)",
		"checked_at": time.Now().UTC(),
	}
	// 空链时不要输出 0001-01-01 这种零值时间：页面会原样显示，看起来像故障。
	if !summary.LastRecord.IsZero() {
		payload["last_recorded_at"] = summary.LastRecord
	}
	c.JSON(http.StatusOK, gin.H{
		"success":        true,
		"trace_id":       competitionTraceID(c),
		"stage":          "audit_verify",
		"status":         "verified",
		"implementation": "application_audit_hash_chain",
		"data":           payload,
	})
}

func (h *Handler) HandleAuditTrace(c *gin.Context) {
	traceID := c.Param("trace_id")
	if !traceIDPattern.MatchString(traceID) {
		writeCompetitionError(c, http.StatusBadRequest, "audit_trace", "invalid trace_id")
		return
	}
	ownerValue, ok := c.Get("user_id")
	owner, ownerOK := ownerValue.(string)
	if !ok || !ownerOK || owner == "" {
		writeCompetitionError(c, http.StatusUnauthorized, "audit_trace", "missing authenticated user identity")
		return
	}
	competitionTraceEvidence.mu.RLock()
	entry, found := competitionTraceEvidence.entries[traceID]
	competitionTraceEvidence.mu.RUnlock()
	// Do not distinguish an unknown trace from another user's trace.
	if !found || entry.UserID != owner {
		writeCompetitionError(c, http.StatusNotFound, "audit_trace", "trace evidence is unavailable")
		return
	}
	// 页面直接从 data.audit_event_hash 取值；哈希原本埋在 evidence 里，
	// 不提到顶层会让「审计哈希」一栏永远显示为破折号。
	eventHash, _ := entry.Evidence["audit_event_hash"].(string)
	c.JSON(http.StatusOK, gin.H{
		"success":  true,
		"trace_id": entry.TraceID,
		"stage":    "audit_trace",
		"status":   "ok",
		"data": gin.H{
			"trace_id":         entry.TraceID,
			"stage":            entry.Stage,
			"status":           entry.Status,
			"started_at":       entry.StartedAt,
			"completed_at":     entry.CompletedAt,
			"latency_ms":       entry.LatencyMS,
			"audit_event_hash": eventHash,
			"evidence":         entry.Evidence,
		},
	})
}
