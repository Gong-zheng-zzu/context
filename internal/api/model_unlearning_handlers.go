package api

import (
	"net/http"
	"os"
	"strings"

	"github.com/contextkeeper/service/internal/middleware"
	"github.com/gin-gonic/gin"
)

// ModelUnlearningResearchHandler is an isolated contract for parameter-level
// unlearning research. It never mutates an Ollama model directly.
type ModelUnlearningResearchHandler struct {
}

func NewModelUnlearningResearchHandler() *ModelUnlearningResearchHandler {
	// The HTTP service has no parameter-update worker. Keep the research
	// contract visible, but never create a synthetic queued job until a real
	// LoRA/QLoRA worker and holdout verifier are installed.
	return &ModelUnlearningResearchHandler{}
}

func RegisterModelUnlearningRoutes(group *gin.RouterGroup, handler *ModelUnlearningResearchHandler) {
	routes := group.Group("/model-unlearning")
	routes.GET("/status", handler.GetStatus)
	routes.POST("/jobs", handler.CreateJob)
	routes.GET("/jobs/:job_id", handler.GetJob)
	routes.POST("/jobs/:job_id/verify", handler.VerifyJob)
}

func (h *ModelUnlearningResearchHandler) GetStatus(c *gin.Context) {
	if !modelUnlearningAuthorized(c) {
		writeCompetitionError(c, http.StatusForbidden, "model_unlearning", "model unlearning requires evaluation scope")
		return
	}
	c.JSON(http.StatusOK, gin.H{
		"success": true, "trace_id": competitionTraceID(c), "stage": "model_unlearning_status",
		"status": "model_unlearning_not_run", "worker_configured": false,
		"data_deletion_verified": false, "model_unlearning_not_run": true, "model_unlearning_verified": false,
		"reason":   "parameter-update worker and holdout verifier are not configured",
		"required": []string{"LoRA/QLoRA forget-retain-holdout worker", "canary and utility verification", "gated Ollama model export"},
	})
}

func (h *ModelUnlearningResearchHandler) CreateJob(c *gin.Context) {
	if !modelUnlearningAuthorized(c) {
		writeCompetitionError(c, http.StatusForbidden, "model_unlearning", "model unlearning requires evaluation scope")
		return
	}
	h.writeNotRun(c, "parameter-update worker and holdout verifier are not configured; MODEL_UNLEARNING_ENABLED is intentionally ignored")
}

func (h *ModelUnlearningResearchHandler) GetJob(c *gin.Context) {
	if !modelUnlearningAuthorized(c) {
		writeCompetitionError(c, http.StatusForbidden, "model_unlearning", "model unlearning requires evaluation scope")
		return
	}
	h.writeNotRun(c, "no model-unlearning job exists because no parameter-update worker is configured")
}

func (h *ModelUnlearningResearchHandler) VerifyJob(c *gin.Context) {
	if !modelUnlearningAuthorized(c) {
		writeCompetitionError(c, http.StatusForbidden, "model_unlearning", "model unlearning requires evaluation scope")
		return
	}
	h.writeNotRun(c, "no model-unlearning job exists because no parameter-update worker is configured")
}

func (h *ModelUnlearningResearchHandler) writeNotRun(c *gin.Context, reason string) {
	c.JSON(http.StatusServiceUnavailable, gin.H{"success": false, "trace_id": competitionTraceID(c), "stage": "model_unlearning", "status": "model_unlearning_not_run", "data_deletion_verified": false, "model_unlearning_not_run": true, "model_unlearning_verified": false, "reason": reason})
}

func modelUnlearningAuthorized(c *gin.Context) bool {
	role, _ := middleware.GetRole(c)
	// 使用统一的角色定义：admin, evaluator, security_auditor
	// 同时兼容旧的 "evaluation" 别名
	if role == "admin" || role == "evaluator" || role == "security_auditor" || role == "evaluation" {
		return true
	}
	// 兼容旧的环境变量配置
	userID, _ := middleware.GetUserID(c)
	evaluationID := strings.TrimSpace(os.Getenv("EVAL_USER_ID"))
	if evaluationID == "" {
		evaluationID = "eval_user_001"
	}
	return userID == evaluationID
}
