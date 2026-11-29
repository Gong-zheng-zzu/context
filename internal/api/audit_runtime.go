package api

import (
	"time"

	"github.com/gin-gonic/gin"
)

// appendRuntimeAudit records a bounded, redacted stage summary in the durable
// application audit chain. Failure is returned to callers that need a proof;
// the in-process trace cache remains a display aid, not the source of record.
func (h *Handler) appendRuntimeAudit(c *gin.Context, stage, status string, evidence map[string]interface{}) string {
	if h == nil || h.auditChain == nil {
		return ""
	}
	payload := map[string]interface{}{
		"stage": stage, "status": status, "trace_id": competitionTraceID(c),
		"recorded_at": time.Now().UTC(), "stage_evidence": redactTraceEvidence(evidence),
	}
	hash, err := h.auditChain.Append(payload)
	if err != nil {
		return ""
	}
	return hash
}
