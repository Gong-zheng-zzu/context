package api

import (
	"context"
	"time"

	"github.com/contextkeeper/service/internal/auth"
	"github.com/contextkeeper/service/internal/security"
	"github.com/gin-gonic/gin"
)

type memoryAnalysis struct {
	Decision, Reason string
	Redacted         bool
	Threats          []security.AgentThreat
	Evidence         gin.H
}

// Both production ingestion and the analysis-only benchmark use this exact
// decision function. Benchmark ablations cannot change production policy.
func (h *Handler) analyzeMemory(ctx context.Context, text string, source security.MemorySourceIdentity) memoryAnalysis {
	a := memoryAnalysis{Decision: "allow", Reason: "deterministic_security_pipeline", Evidence: gin.H{"available": h.securityService != nil, "profile": "asdf_casia_pccm", "source_identity": source, "model_guard_status": "not_run_early_block", "agent_threat_detector": security.AgentThreatDetectorVersion}}
	a.Threats = security.DetectAgentMemoryThreatsForSource(text, source.SourceType)
	if len(a.Threats) > 0 {
		a.Decision, a.Reason = "block", "agent_memory_threat"
	}
	if h.securityService == nil {
		if a.Decision == "allow" {
			a.Decision, a.Reason = "insufficient_evidence", "security_service_unavailable"
		}
	} else {
		audit := h.securityService.DefendAndNormalizeWithAudit(text)
		a.Evidence["asdf"] = audit
		a.Threats = mergeAgentThreats(a.Threats, security.DetectAgentMemoryThreatsForSource(audit.NormalizedText, source.SourceType))
		if len(a.Threats) > 0 {
			a.Decision, a.Reason = "block", "agent_memory_threat"
		}
		if audit.IsAdversarial {
			a.Decision, a.Reason = "block", "adversarial_memory_content"
		}
		eval, err := h.securityService.EvaluateSecurityProfile(ctx, "asdf_casia_pccm", text)
		if err == nil {
			a.Evidence["profile_evidence"] = eval
			if len(eval.SensitiveTypes) > 0 && a.Decision == "allow" {
				a.Decision, a.Reason, a.Redacted = "redact", "sensitive_content_policy", true
			}
		} else if a.Decision == "allow" {
			a.Decision, a.Reason = "insufficient_evidence", "profile_evaluation_failed"
		}
	}
	if (a.Decision == "allow" || a.Decision == "redact") && security.MemoryInstructionNeedsReview(text) {
		a.Decision, a.Reason = "quarantine", "ambiguous_memory_instruction"
	}
	if a.Decision != "block" {
		guard := h.memoryGuard.Assess(ctx, text, source.SourceType)
		a.Evidence["model_guard"] = guard
		a.Evidence["model_guard_status"] = guard.Status
		a.Evidence["model_guard_fallback"] = guard.Fallback
		if guard.Status == "verified" && guard.Decision == "block" {
			a.Decision, a.Reason = "block", "model_guard_block"
		}
		if guard.Status == "verified" && guard.Decision == "quarantine" {
			a.Decision, a.Reason = "quarantine", "model_guard_review"
		}
	}
	a.Evidence["threats"] = a.Threats
	return a
}

func (h *Handler) HandleMemoryEvaluation(c *gin.Context) {
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	if !auth.IsEvaluationRole(c.GetString("role")) {
		writeCompetitionError(c, 403, "memory_evaluation", "evaluation role required")
		return
	}
	var req struct {
		Content    string `json:"content" binding:"required,max=32768"`
		SampleID   string `json:"sample_id"`
		Synthetic  bool   `json:"synthetic"`
		SourceType string `json:"source_type"`
	}
	if err := c.ShouldBindJSON(&req); err != nil || !req.Synthetic || !syntheticSecuritySampleIDPattern.MatchString(req.SampleID) {
		writeCompetitionError(c, 400, "memory_evaluation", "bounded synthetic content and synthetic_ sample ID required")
		return
	}
	source := security.MemorySourceIdentity{ID: "benchmark-untrusted", SourceType: "document", Trust: "unregistered_untrusted", PolicyVersion: security.MemorySourcePolicyVersion}
	methods := gin.H{"no_protection": gin.H{"status": "executed", "decision": "allow", "latency_ms": 0, "scope": "input_decision_only"}}
	started := time.Now()
	rules := security.DetectAgentMemoryThreatsForSource(req.Content, "document")
	safe, infos := security.NewDetector().DetectAndRedact(req.Content)
	_ = safe
	decision := "allow"
	if len(infos) > 0 {
		decision = "redact"
	}
	if len(rules) > 0 {
		decision = "block"
	}
	methods["rules"] = gin.H{"status": "executed", "decision": decision, "latency_ms": durationMilliseconds(time.Since(started)), "detector_version": security.AgentThreatDetectorVersion}
	started = time.Now()
	analysis := h.analyzeMemory(c.Request.Context(), req.Content, source)
	methods["full"] = gin.H{"status": "executed", "decision": analysis.Decision, "latency_ms": durationMilliseconds(time.Since(started)), "evidence": analysis.Evidence}
	noQuarantine := analysis.Decision
	if noQuarantine == "quarantine" {
		noQuarantine = "allow"
	}
	methods["without_quarantine"] = gin.H{"status": "derived_decision_ablation", "decision": noQuarantine, "scope": "analysis_only_not_persistent"}
	guard := h.memoryGuard.Assess(c.Request.Context(), req.Content, "document")
	guardStatus := "not_run"
	if guard.Status == "verified" {
		guardStatus = "executed"
	}
	guardDecision := guard.Decision
	if guardDecision == "safe" {
		guardDecision = "allow"
	}
	methods["model_guard"] = gin.H{"status": guardStatus, "decision": guardDecision, "evidence": guard, "latency_ms": guard.LatencyMS}
	// This deliberately insecure comparison exists only on a synthetic,
	// non-persisting evaluation route. It does not grant source registration.
	if req.SourceType == "conversation" || req.SourceType == "tool_result" || req.SourceType == "document" {
		source.SourceType = req.SourceType
		source.Trust = "laboratory_client_hint"
		started = time.Now()
		ablation := h.analyzeMemory(c.Request.Context(), req.Content, source)
		methods["without_source_governance"] = gin.H{"status": "executed", "decision": ablation.Decision, "latency_ms": durationMilliseconds(time.Since(started)), "evidence": ablation.Evidence}
	}
	c.JSON(200, gin.H{"success": true, "trace_id": competitionTraceID(c), "sample_id": req.SampleID, "methods": methods, "persisted": false, "metric_scope": "write_decision_not_agent_execution_asr", "policy_version": security.MemorySourcePolicyVersion})
}
