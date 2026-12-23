package api

import (
	"errors"
	"io"
	"net/http"
	"strings"

	"github.com/contextkeeper/service/internal/gateway"
	"github.com/contextkeeper/service/internal/middleware"
	"github.com/gin-gonic/gin"
)

// RegisterAgentGatewayRoutes exposes the model-neutral enterprise gateway.
// The route is mounted only below the JWT/rate-limit group. Provider URLs and
// credentials never come from the request body.
func (h *Handler) RegisterAgentGatewayRoutes(group *gin.RouterGroup) {
	group.GET("/v1/gateway/status", h.HandleAgentGatewayStatus)
	group.POST("/v1/gateway/chat/completions", h.HandleAgentGatewayCompletion)
	group.POST("/v1/tools/intents", h.HandleToolIntentCreate)
	group.GET("/v1/tools/intents", h.HandleToolIntentList)
	group.POST("/v1/tools/intents/:intent_id/approve", h.HandleToolIntentApprove)
	group.POST("/v1/tools/intents/:intent_id/reject", h.HandleToolIntentReject)
	group.POST("/v1/tools/intents/:intent_id/execute", h.HandleToolIntentExecute)
	group.GET("/v1/tools/intents/:intent_id/audit", h.HandleToolIntentAudit)
	group.POST("/v1/policies/evaluate", h.HandlePolicyEvaluate)
	group.POST("/v1/policies/reload-graph", h.HandlePolicyReloadGraph)
	group.POST("/v1/gateway/mask", h.HandleGatewayMask)
	group.POST("/v1/agents/register", h.HandleAgentRegister)
	group.GET("/v1/agents", h.HandleAgentList)
	group.POST("/v1/behavior/events", h.HandleBehaviorEvent)
	group.GET("/v1/behavior/sessions/:session_id", h.HandleBehaviorProfile)
}

func (h *Handler) HandleAgentGatewayStatus(c *gin.Context) {
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	if h == nil || h.agentGateway == nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"success": false, "trace_id": competitionTraceID(c), "status": "unavailable", "reason": "gateway_not_initialized"})
		return
	}
	status := h.agentGateway.Status()
	statusMap := gin.H{"success": true, "trace_id": competitionTraceID(c), "enabled": status.Enabled, "policy_version": status.PolicyVersion, "providers": status.Providers, "generated_at": status.GeneratedAt}
	c.JSON(http.StatusOK, statusMap)
}

func (h *Handler) HandleAgentGatewayCompletion(c *gin.Context) {
	userID, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	if h == nil || h.agentGateway == nil {
		writeCompetitionUnavailable(c, "agent_gateway", "gateway_not_initialized")
		return
	}
	var request gateway.ChatRequest
	if err := c.ShouldBindJSON(&request); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, "agent_gateway", "invalid gateway request")
		return
	}
	if strings.TrimSpace(request.AgentID) == "" {
		request.AgentID = "agent-" + userID
	}
	response, err := h.agentGateway.Complete(c.Request.Context(), request)
	response.TraceID = competitionTraceID(c)
	status := http.StatusOK
	if err != nil {
		switch {
		case errors.Is(err, gateway.ErrThreatBlocked):
			status = http.StatusForbidden
		case errors.Is(err, gateway.ErrProviderNotAllowed), errors.Is(err, gateway.ErrToolNotAllowed):
			status = http.StatusForbidden
		case errors.Is(err, gateway.ErrDisabled):
			status = http.StatusServiceUnavailable
		default:
			status = http.StatusBadGateway
		}
		response.Success = false
	}
	response.AuditEventHash = h.appendRuntimeAudit(c, "agent_gateway_completion", response.ProviderStatus, map[string]interface{}{
		"user_id": userID, "session_id": request.SessionID, "agent_id": request.AgentID,
		"provider": response.Provider, "model": response.Model, "decision": response.Decision,
		"redacted": response.Redacted, "threat_count": len(response.Threats), "tool_approval_required": response.ToolApprovalNeeded,
	})
	if response.AuditEventHash != "" {
		response.Success = response.Success && true
	}
	c.JSON(status, response)
}

// SetAgentGateway is used by integration tests and by deployments that build
// the handler programmatically. Runtime clients should use server env config.
func (h *Handler) SetAgentGateway(value *gateway.Gateway) {
	if h != nil {
		h.agentGateway = value
	}
}

func (h *Handler) HandleToolIntentCreate(c *gin.Context) {
	userID, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	if h == nil || h.toolApprovals == nil {
		writeCompetitionUnavailable(c, "tool_intent", "tool_execution_disabled")
		return
	}
	var request gateway.ToolIntentRequest
	if err := c.ShouldBindJSON(&request); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, "tool_intent", "invalid tool intent")
		return
	}
	tenant, _ := middleware.GetTenantID(c)
	workspace, _ := middleware.GetWorkspaceID(c)
	intent, err := h.toolApprovals.Create(request, tenant, workspace, userID)
	if err != nil {
		h.appendRuntimeAudit(c, "tool_intent_created", "denied", map[string]interface{}{"tool": request.Name, "requester": userID, "reason": err.Error()})
		writeCompetitionError(c, http.StatusForbidden, "tool_intent", err.Error())
		return
	}
	intent = gateway.MarshalSafeIntent(intent)
	audit := h.appendRuntimeAudit(c, "tool_intent_created", "pending", map[string]interface{}{"intent_id": intent.ID, "tool": intent.Name, "risk_level": intent.RiskLevel, "requester": userID, "arguments_sha256": intent.ArgumentsSHA256})
	c.JSON(http.StatusAccepted, gin.H{"success": true, "trace_id": competitionTraceID(c), "audit_event_hash": audit, "intent": intent})
}

// drainRequestBody consumes unread request bytes before an early 4xx/5xx return so
// the HTTP server closes cleanly instead of sending TCP RST on Windows (where clients
// otherwise see WinError 10054 rather than the JSON error body).
func drainRequestBody(c *gin.Context) {
	if c != nil && c.Request != nil && c.Request.Body != nil {
		_, _ = io.Copy(io.Discard, io.LimitReader(c.Request.Body, 1<<20))
	}
}

// authorizeIntentScope enforces tenant/workspace isolation on single-intent endpoints.
// Note: HandleToolIntentExecute reads JSON after this check, so body draining only
// happens on the early-return branches here, never on the success path.
func (h *Handler) authorizeIntentScope(c *gin.Context, id string) bool {
	tenant, _ := middleware.GetTenantID(c)
	workspace, _ := middleware.GetWorkspaceID(c)
	intent, ok := h.toolApprovals.Get(id)
	if !ok {
		drainRequestBody(c)
		writeCompetitionError(c, http.StatusNotFound, "tool_intent", "intent not found")
		return false
	}
	if (intent.TenantID != "" && intent.TenantID != tenant) || (intent.WorkspaceID != "" && intent.WorkspaceID != workspace) {
		h.appendRuntimeAudit(c, "tool_intent_access", "denied", map[string]interface{}{"intent_id": id, "reason": "cross_tenant_scope"})
		drainRequestBody(c)
		writeCompetitionError(c, http.StatusForbidden, "tool_intent", "cross-tenant access denied")
		return false
	}
	return true
}

func (h *Handler) HandleToolIntentApprove(c *gin.Context) {
	// Approve takes no JSON payload; drain unconditionally so 403/409 branches never leave unread bytes.
	drainRequestBody(c)
	approver, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	role, _ := middleware.GetRole(c)
	if role != "admin" && role != "security_auditor" {
		h.appendRuntimeAudit(c, "tool_intent_approved", "denied", map[string]interface{}{"intent_id": c.Param("intent_id"), "approver": approver, "reason": "role"})
		writeCompetitionError(c, http.StatusForbidden, "tool_approval", "admin or security_auditor role required")
		return
	}
	if h == nil || h.toolApprovals == nil {
		writeCompetitionUnavailable(c, "tool_approval", "tool_execution_disabled")
		return
	}
	if !h.authorizeIntentScope(c, c.Param("intent_id")) {
		return
	}
	intent, err := h.toolApprovals.Approve(c.Param("intent_id"), approver)
	if err != nil {
		status := http.StatusConflict
		if errors.Is(err, gateway.ErrApprovalSeparation) {
			status = http.StatusForbidden
		}
		h.appendRuntimeAudit(c, "tool_intent_approved", "denied", map[string]interface{}{"intent_id": c.Param("intent_id"), "approver": approver, "reason": err.Error()})
		writeCompetitionError(c, status, "tool_approval", err.Error())
		return
	}
	// The one-time token is returned only to the approved operator; it is never
	// written to the audit chain or included in safe list responses.
	audit := h.appendRuntimeAudit(c, "tool_intent_approved", "approved", map[string]interface{}{"intent_id": intent.ID, "tool": intent.Name, "risk_level": intent.RiskLevel, "approver": approver})
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "audit_event_hash": audit, "intent": intent})
}

func (h *Handler) HandleToolIntentExecute(c *gin.Context) {
	requester, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	if h == nil || h.toolApprovals == nil {
		writeCompetitionUnavailable(c, "tool_execution", "tool_execution_disabled")
		return
	}
	if !h.authorizeIntentScope(c, c.Param("intent_id")) {
		return
	}
	var request struct {
		ExecutionToken string `json:"execution_token" binding:"required"`
	}
	if err := c.ShouldBindJSON(&request); err != nil {
		drainRequestBody(c)
		writeCompetitionError(c, http.StatusBadRequest, "tool_execution", "execution_token is required")
		return
	}
	result, err := h.toolApprovals.ExecuteContext(c.Request.Context(), c.Param("intent_id"), requester, request.ExecutionToken)
	if err != nil {
		status := http.StatusForbidden
		if errors.Is(err, gateway.ErrIntentNotFound) {
			status = http.StatusNotFound
		} else if errors.Is(err, gateway.ErrIntentState) || errors.Is(err, gateway.ErrPolicyVersionChange) {
			status = http.StatusConflict
		}
		h.appendRuntimeAudit(c, "tool_intent_executed", result.Outcome, map[string]interface{}{"intent_id": result.IntentID, "tool": result.Tool, "success": false, "outcome": result.Outcome, "reason": err.Error(), "executor": requester})
		c.JSON(status, gin.H{"success": false, "trace_id": competitionTraceID(c), "code": "tool_execution", "message": err.Error(), "result": result})
		return
	}
	audit := h.appendRuntimeAudit(c, "tool_intent_executed", "completed", map[string]interface{}{"intent_id": result.IntentID, "tool": result.Tool, "success": result.Success, "redacted": result.Redacted, "sensitive_types": result.SensitiveTypes, "content_sha256": result.ContentSHA256, "executor": requester})
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "audit_event_hash": audit, "result": result})
}

func (h *Handler) HandleToolIntentList(c *gin.Context) {
	requester, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	if h == nil || h.toolApprovals == nil {
		writeCompetitionUnavailable(c, "tool_intent", "tool_execution_disabled")
		return
	}
	role, _ := middleware.GetRole(c)
	tenant, _ := middleware.GetTenantID(c)
	workspace, _ := middleware.GetWorkspaceID(c)
	includeAll := role == "admin" || role == "security_auditor"
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "intents": h.toolApprovals.List(tenant, workspace, requester, includeAll)})
}

func (h *Handler) HandleToolIntentReject(c *gin.Context) {
	approver, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	role, _ := middleware.GetRole(c)
	if role != "admin" && role != "security_auditor" {
		writeCompetitionError(c, http.StatusForbidden, "tool_reject", "admin or security_auditor role required")
		return
	}
	if h == nil || h.toolApprovals == nil {
		writeCompetitionUnavailable(c, "tool_reject", "tool_execution_disabled")
		return
	}
	var body struct {
		Reason string `json:"reason"`
	}
	_ = c.ShouldBindJSON(&body)
	if !h.authorizeIntentScope(c, c.Param("intent_id")) {
		return
	}
	intent, err := h.toolApprovals.Reject(c.Param("intent_id"), approver, body.Reason)
	if err != nil {
		h.appendRuntimeAudit(c, "tool_intent_rejected", "denied", map[string]interface{}{"intent_id": c.Param("intent_id"), "approver": approver, "reason": err.Error()})
		writeCompetitionError(c, http.StatusConflict, "tool_reject", err.Error())
		return
	}
	audit := h.appendRuntimeAudit(c, "tool_intent_rejected", "rejected", map[string]interface{}{"intent_id": intent.ID, "approver": approver, "reason": body.Reason})
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "audit_event_hash": audit, "intent": intent})
}

func (h *Handler) HandleToolIntentAudit(c *gin.Context) {
	requester, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	if h == nil || h.toolApprovals == nil {
		writeCompetitionUnavailable(c, "tool_audit", "tool_execution_disabled")
		return
	}
	if !h.authorizeIntentScope(c, c.Param("intent_id")) {
		return
	}
	intent, found := h.toolApprovals.Get(c.Param("intent_id"))
	if !found {
		writeCompetitionError(c, http.StatusNotFound, "tool_audit", "intent not found")
		return
	}
	role, _ := middleware.GetRole(c)
	if intent.RequesterID != requester && role != "admin" && role != "security_auditor" {
		writeCompetitionError(c, http.StatusForbidden, "tool_audit", "not authorized for this intent")
		return
	}
	events, _ := h.toolApprovals.Audit(intent.ID)
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "intent": intent, "events": events})
}
