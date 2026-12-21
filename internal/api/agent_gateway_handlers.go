package api

import (
	"errors"
	"net/http"
	"strings"

	"github.com/contextkeeper/service/internal/gateway"
	"github.com/gin-gonic/gin"
)

// RegisterAgentGatewayRoutes exposes the model-neutral enterprise gateway.
// The route is mounted only below the JWT/rate-limit group. Provider URLs and
// credentials never come from the request body.
func (h *Handler) RegisterAgentGatewayRoutes(group *gin.RouterGroup) {
	group.GET("/v1/gateway/status", h.HandleAgentGatewayStatus)
	group.POST("/v1/gateway/chat/completions", h.HandleAgentGatewayCompletion)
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
