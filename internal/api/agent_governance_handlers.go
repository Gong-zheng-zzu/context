package api

import (
	"net/http"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/gateway"
	"github.com/contextkeeper/service/internal/middleware"
	"github.com/gin-gonic/gin"
)

type AgentRegistration struct {
	AgentID     string   `json:"agent_id"`
	Name        string   `json:"name"`
	TenantID    string   `json:"tenant_id"`
	WorkspaceID string   `json:"workspace_id"`
	OwnerID     string   `json:"owner_id"`
	AllowedTools []string `json:"allowed_tools,omitempty"`
	CreatedAt   time.Time `json:"created_at"`
}

func (h *Handler) ensureGovernanceEngines() {
	if h.permissionEngine == nil || h.behaviorTracker == nil {
		if h.behaviorTracker == nil {
			h.behaviorTracker = gateway.NewBehaviorTracker()
		}
		if h.permissionEngine == nil {
			h.permissionEngine = gateway.NewPermissionEngine(nil, h.behaviorTracker)
		}
	}
	if h.agentRegistry == nil {
		h.agentRegistry = map[string]AgentRegistration{}
	}
}

func (h *Handler) HandlePolicyEvaluate(c *gin.Context) {
	userID, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	h.ensureGovernanceEngines()
	var req gateway.PermissionRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, "policy_evaluate", "invalid policy request")
		return
	}
	if req.UserID == "" {
		req.UserID = userID
	}
	if len(req.Roles) == 0 {
		role, _ := middleware.GetRole(c)
		req.Roles = []string{role}
	}
	result := h.permissionEngine.Evaluate(req)
	audit := h.appendRuntimeAudit(c, "policy_evaluate", result.Decision, map[string]interface{}{
		"user_id": userID, "tool": req.Tool, "action": req.Action, "path": req.Resource.Path,
		"decision": result.Decision, "hard_denied": result.HardDenied, "risk": result.Risk,
	})
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "audit_event_hash": audit, "policy": result})
}

func (h *Handler) HandleAgentRegister(c *gin.Context) {
	userID, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}
	var req struct {
		AgentID      string   `json:"agent_id" binding:"required"`
		Name         string   `json:"name" binding:"required"`
		AllowedTools []string `json:"allowed_tools"`
	}
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, "agent_register", "agent_id and name are required")
		return
	}
	tenant, _ := middleware.GetTenantID(c)
	workspace, _ := middleware.GetWorkspaceID(c)
	reg := AgentRegistration{AgentID: strings.TrimSpace(req.AgentID), Name: req.Name, TenantID: tenant, WorkspaceID: workspace, OwnerID: userID, AllowedTools: req.AllowedTools, CreatedAt: time.Now().UTC()}
	h.agentRegistryMu.Lock()
	h.ensureGovernanceEngines()
	h.agentRegistry[tenant+":"+reg.AgentID] = reg
	h.agentRegistryMu.Unlock()
	audit := h.appendRuntimeAudit(c, "agent_registered", "registered", map[string]interface{}{"agent_id": reg.AgentID, "tenant_id": tenant})
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "audit_event_hash": audit, "agent": reg})
}

func (h *Handler) HandleAgentList(c *gin.Context) {
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	tenant, _ := middleware.GetTenantID(c)
	h.agentRegistryMu.Lock()
	h.ensureGovernanceEngines()
	items := []AgentRegistration{}
	for _, item := range h.agentRegistry {
		if tenant == "" || item.TenantID == tenant {
			items = append(items, item)
		}
	}
	h.agentRegistryMu.Unlock()
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "agents": items})
}

func (h *Handler) HandleBehaviorEvent(c *gin.Context) {
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	h.ensureGovernanceEngines()
	var ev gateway.BehaviorEvent
	if err := c.ShouldBindJSON(&ev); err != nil || strings.TrimSpace(ev.SessionID) == "" || strings.TrimSpace(ev.Kind) == "" {
		writeCompetitionError(c, http.StatusBadRequest, "behavior_event", "session_id and kind are required")
		return
	}
	risk, patterns := h.behaviorTracker.RecordEvent(ev)
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "risk_score": risk, "patterns": patterns})
}

func (h *Handler) HandleBehaviorProfile(c *gin.Context) {
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	h.ensureGovernanceEngines()
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "profile": h.behaviorTracker.Profile(c.Param("session_id"))})
}
