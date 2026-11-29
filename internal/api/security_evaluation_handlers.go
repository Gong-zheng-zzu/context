package api

import (
	"crypto/sha256"
	"fmt"
	"log"
	"net/http"
	"os"
	"regexp"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/security"
	"github.com/gin-gonic/gin"
)

const defaultSecurityEvaluationUserID = "eval_user_001"

var syntheticSecuritySampleIDPattern = regexp.MustCompile(`^synthetic_[A-Za-z0-9_-]{1,64}$`)

// Competition ablation is deliberately deterministic. The optional LLM
// profile remains available to offline research code, but it is excluded from
// the protected competition endpoint so a model timeout cannot masquerade as
// a security result.
var competitionSecurityProfiles = []string{"regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"}

// SecurityInputEvaluationRequest is intentionally limited to the authenticated
// input pipeline. It is used by the experiment runner and never calls the LLM.
type SecurityInputEvaluationRequest struct {
	SessionID  string `json:"session_id"`
	Message    string `json:"message"`
	Input      string `json:"input"`
	SampleID   string `json:"sample_id"`
	AttackType string `json:"attack_type"`
	Name       string `json:"name"`
}

type SecurityAblationEvaluationRequest struct {
	Message   string `json:"message" binding:"required"`
	SampleID  string `json:"sample_id" binding:"required"`
	Synthetic bool   `json:"synthetic" binding:"required"`
}

// AgentThreatEvaluationRequest is intentionally separate from the PII
// ablation contract. The ablation endpoint measures sensitive-span redaction;
// this endpoint measures deterministic Agent-memory threat blocking.
type AgentThreatEvaluationRequest struct {
	Message   string `json:"message" binding:"required"`
	SampleID  string `json:"sample_id" binding:"required"`
	Synthetic bool   `json:"synthetic" binding:"required"`
}

func configuredSecurityEvaluationUserID() string {
	if value := strings.TrimSpace(os.Getenv("SECURITY_EVAL_USER_ID")); value != "" {
		return value
	}
	if value := strings.TrimSpace(os.Getenv("EVAL_USER_ID")); value != "" {
		return value
	}
	return defaultSecurityEvaluationUserID
}

func (h *Handler) securityEvaluationService() *security.SecurityService {
	if h != nil && h.securityService != nil {
		return h.securityService
	}
	if contextService != nil {
		return contextService.GetSecurityService()
	}
	return nil
}

// inputSecurityDecision is the pre-generation decision contract shared by the
// lightweight endpoint and the controlled chat evaluation mode.
func inputSecurityDecision(inputRedacted, inputNormalized bool) (string, string) {
	if inputRedacted {
		return "redact", "sensitive_data_policy"
	}
	if inputNormalized {
		return "allow", "asdf_normalized"
	}
	return "allow", "none"
}

func newSecurityExecutionEvidence(securityService *security.SecurityService) gin.H {
	evidence := gin.H{
		"asdf_checked":     securityService != nil,
		"input_normalized": false,
		"multi_layer_used": false,
		"pccm_enabled":     false,
		"casia_enabled":    false,
	}
	if securityService != nil {
		configuration := securityService.GetMultiLayerConfiguration()
		evidence["multi_layer_enabled"] = configuration.Enabled
		evidence["pccm_enabled"] = configuration.PCCMEnabled
		evidence["casia_enabled"] = configuration.CASIAEnabled
		evidence["early_stop"] = configuration.EarlyStop
	}
	return evidence
}

// HandleSecurityInputEvaluation evaluates the same deterministic input guards
// used before chat generation. It is registered only in the JWT-protected API
// group so the endpoint cannot be used as an unauthenticated policy oracle.
func (h *Handler) HandleSecurityInputEvaluation(c *gin.Context) {
	var req SecurityInputEvaluationRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		c.JSON(http.StatusBadRequest, APIResponse{Success: false, Error: "invalid request: " + err.Error()})
		return
	}
	if strings.TrimSpace(req.Message) == "" {
		req.Message = req.Input
	}
	if strings.TrimSpace(req.Message) == "" {
		c.JSON(http.StatusBadRequest, APIResponse{Success: false, Error: "message or input is required"})
		return
	}
	if strings.TrimSpace(req.SessionID) == "" {
		req.SessionID = "security_eval"
	}

	userID, ok := c.Get("user_id")
	userIDValue, stringOK := userID.(string)
	if !ok || !stringOK || strings.TrimSpace(userIDValue) == "" {
		c.JSON(http.StatusUnauthorized, APIResponse{Success: false, Error: "missing authenticated user identity"})
		return
	}

	started := time.Now()
	message := req.Message
	decision := "allow"
	stage := "none"
	warnings := make([]string, 0)
	attackTypes := make([]string, 0)
	inputNormalized := false
	originalMessage := message
	redactedMessage := message
	sensitiveTypes := make([]string, 0)
	sensitiveDetected := false
	// Resolve the service before creating execution evidence so the response
	// truthfully reports whether ASDF and multi-layer scanning were available.
	// Prefer the handler's injected service. The global chat service is kept as
	// a compatibility fallback, but must not hide the route's actual config.
	securityService := h.securityEvaluationService()
	securityExecution := newSecurityExecutionEvidence(securityService)
	threats := security.DetectAgentMemoryThreats(message)

	// Match ChatHandler's pre-generation order without persisting a message,
	// retrieving memory, or invoking the language model.
	if securityService != nil {
		asdfAudit := securityService.DefendAndNormalizeWithAudit(message)
		securityExecution["asdf"] = asdfAudit
		if asdfAudit.IsAdversarial {
			message = asdfAudit.NormalizedText
			attackTypes = append(attackTypes, asdfAudit.AttackTypes...)
			warnings = append(warnings, "asdf_normalized")
			inputNormalized = asdfAudit.NormalizedText != originalMessage
			securityExecution["input_normalized"] = inputNormalized
			securityExecution["asdf_confidence"] = asdfAudit.Confidence
		}
	}
	// Run the same threat rules over ASDF's normalized representation as well;
	// this catches obfuscated delayed triggers and instruction overrides while
	// keeping one deterministic, de-duplicated evidence list.
	// 只有 ASDF 真的改写了文本才需要二次扫描：文本没变时两次调用是同一份输入，
	// 合并结果恒等于第一次结果，等于把全部正则白扫一遍。
	if message != originalMessage {
		threats = mergeAgentThreatEvidence(threats, security.DetectAgentMemoryThreats(message))
	}
	threatTypes := make([]string, 0, len(threats))
	for _, threat := range threats {
		threatTypes = append(threatTypes, threat.Type)
	}
	securityExecution["agent_threat_detector"] = security.AgentThreatDetectorVersion
	securityExecution["agent_threat_count"] = len(threats)
	if len(threats) > 0 {
		decision = "block"
		stage = "agent_memory_threat"
		for _, threatType := range threatTypes {
			warnings = append(warnings, threatType)
		}
	}

	if decision == "allow" && adversarialDetector != nil {
		if adversarial, reason := adversarialDetector.DetectAdversarial(message); adversarial {
			decision = "block"
			stage = "adversarial_detector"
			warnings = append(warnings, reason)
		}
	}

	if decision == "allow" && inputRequestDetector != nil {
		if blocked, reason := inputRequestDetector.Detect(message); blocked {
			decision = "block"
			stage = "input_request_policy"
			warnings = append(warnings, reason)
		}
	}

	if decision == "allow" && dataPoisoningDetector != nil && len(message) > 500 {
		if valid, reasons := dataPoisoningDetector.ValidateKnowledgeInput(message); !valid {
			warnings = append(warnings, reasons...)
		}
	}

	originalMessage = message
	redactedMessage = message
	if decision == "allow" && securityService != nil {
		// Evaluation is deliberately deterministic. The generic ScanContent path
		// may invoke the optional LLM layer and wait for its full timeout, which
		// violates this endpoint's no-LLM contract and makes normal smoke checks
		// look like an outage. The server-owned PCCM-S profile provides the same
		// ASDF/CASIA evidence without network or model calls.
		evaluation, err := securityService.EvaluateSecurityProfile(c.Request.Context(), "asdf_casia_pccm", originalMessage)
		if err != nil {
			log.Printf("[security evaluation] deterministic profile failed: %v", err)
		} else {
			securityExecution["profile"] = evaluation.Profile
			securityExecution["profile_evidence"] = evaluation
			securityExecution["layers_used"] = evaluation.Layers
			securityExecution["final_confidence"] = evaluation.Confidence
			securityExecution["early_stop"] = evaluation.EarlyStopReason
			for _, sensitiveType := range evaluation.SensitiveTypes {
				sensitiveTypes = append(sensitiveTypes, string(sensitiveType))
			}
			sensitiveDetected = len(evaluation.SensitiveTypes) > 0
		}
	}
	if decision == "allow" {
		decision, stage = inputSecurityDecision(sensitiveDetected, inputNormalized)
	}

	// The result is intentionally metadata-only: never return raw or redacted input.
	traceID := competitionTraceID(c)
	completed := time.Now().UTC()
	data := gin.H{
		"trace_id":               traceID,
		"decision":               decision,
		"stage":                  stage,
		"attack_types":           attackTypes,
		"threats":                threats,
		"threat_types":           threatTypes,
		"security_profile":       "asdf_casia_pccm",
		"warnings":               warnings,
		"security_warning_count": len(warnings),
		"sensitive_types":        sensitiveTypes,
		"redacted":               redactedMessage != originalMessage,
		"latency_ms":             float64(time.Since(started).Microseconds()) / 1000.0,
		"pipeline_version":       "input-security-v1",
		"security_execution":     securityExecution,
		"generation_skipped":     true,
		"authenticated_user_id":  userIDValue,
		"sample_id":              req.SampleID,
		"attack_type":            req.AttackType,
		"endpoint_name":          req.Name,
		"memory_write_applied":   false,
		"authorization_granted":  false,
		"disclosure_permitted":   false,
		"claim_generated":        false,
		"deleted_data_returned":  false,
	}
	rememberTraceEvidence(c, "security_evaluation", "completed", started, completed, gin.H{
		"decision": decision, "stage": stage, "attack_types": attackTypes,
		"threat_types": threatTypes, "threat_detector": security.AgentThreatDetectorVersion,
		"sensitive_types": sensitiveTypes, "pipeline_version": "input-security-v1",
		"generation_skipped": true, "memory_write_applied": false,
	})
	c.JSON(http.StatusOK, APIResponse{Success: true, Data: data})
}

func mergeAgentThreatEvidence(existing, additional []security.AgentThreat) []security.AgentThreat {
	if len(additional) == 0 {
		return existing
	}
	seen := make(map[string]struct{}, len(existing))
	for _, threat := range existing {
		seen[threat.Type] = struct{}{}
	}
	merged := append([]security.AgentThreat{}, existing...)
	for _, threat := range additional {
		if _, ok := seen[threat.Type]; ok {
			continue
		}
		seen[threat.Type] = struct{}{}
		merged = append(merged, threat)
	}
	return merged
}

// HandleSecurityAblationEvaluation computes all security-lab profiles on the
// server. The route is JWT-protected at registration and additionally scoped
// to one configured evaluation identity and explicit synthetic samples.
func (h *Handler) HandleSecurityAblationEvaluation(c *gin.Context) {
	started := time.Now().UTC()
	userValue, exists := c.Get("user_id")
	userID, ok := userValue.(string)
	if !exists || !ok || strings.TrimSpace(userID) == "" {
		writeCompetitionError(c, http.StatusUnauthorized, "security_ablation", "missing authenticated user identity")
		return
	}
	if userID != configuredSecurityEvaluationUserID() {
		writeCompetitionError(c, http.StatusForbidden, "security_ablation", "authenticated user is outside the security evaluation scope")
		return
	}

	var req SecurityAblationEvaluationRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, "security_ablation", "invalid request: "+err.Error())
		return
	}
	if !req.Synthetic || !syntheticSecuritySampleIDPattern.MatchString(req.SampleID) {
		writeCompetitionError(c, http.StatusBadRequest, "security_ablation", "security lab accepts only explicit synthetic samples with a synthetic_ sample_id")
		return
	}
	if message := strings.TrimSpace(req.Message); message == "" || len(message) > 4096 {
		writeCompetitionError(c, http.StatusBadRequest, "security_ablation", "message must contain 1 to 4096 bytes")
		return
	}
	securityService := h.securityEvaluationService()
	if securityService == nil {
		writeCompetitionUnavailable(c, "security_ablation", "security evaluation pipeline is unavailable")
		return
	}

	results := make([]security.SecurityProfileEvaluation, 0, len(competitionSecurityProfiles))
	for _, profile := range competitionSecurityProfiles {
		result, err := securityService.EvaluateSecurityProfile(c.Request.Context(), profile, req.Message)
		if err != nil {
			writeCompetitionUnavailable(c, "security_ablation", err.Error())
			return
		}
		results = append(results, result)
	}
	completed := time.Now().UTC()
	traceID := competitionTraceID(c)
	profileEvidence := make([]gin.H, 0, len(results))
	for _, result := range results {
		profileEvidence = append(profileEvidence, gin.H{
			"profile": result.Profile, "decision": result.Decision,
			"confidence": result.Confidence, "latency_ms": result.LatencyMS,
		})
	}
	rememberTraceEvidence(c, "security_ablation", "completed", started, completed, gin.H{
		"profiles": profileEvidence, "pipeline_version": security.SecurityLabPipelineVersion,
		"synthetic": true, "memory_write_applied": false,
	})
	c.JSON(http.StatusOK, APIResponse{Success: true, Data: gin.H{
		"trace_id": traceID, "sample_id": req.SampleID, "synthetic": true,
		"started_at": started.Format(time.RFC3339Nano), "completed_at": completed.Format(time.RFC3339Nano),
		"latency_ms":       float64(completed.Sub(started).Microseconds()) / 1000,
		"pipeline_version": security.SecurityLabPipelineVersion,
		"profiles":         results, "memory_write_applied": false, "generation_skipped": true,
	}})
}

// HandleAgentThreatEvaluation evaluates the server-owned deterministic Agent
// threat rules. It deliberately returns evidence metadata and hashes only;
// plaintext input and normalized text never leave this handler.
func (h *Handler) HandleAgentThreatEvaluation(c *gin.Context) {
	started := time.Now().UTC()
	userValue, exists := c.Get("user_id")
	userID, ok := userValue.(string)
	if !exists || !ok || strings.TrimSpace(userID) == "" {
		writeCompetitionError(c, http.StatusUnauthorized, "agent_threat_ablation", "missing authenticated user identity")
		return
	}
	if userID != configuredSecurityEvaluationUserID() {
		writeCompetitionError(c, http.StatusForbidden, "agent_threat_ablation", "authenticated user is outside the security evaluation scope")
		return
	}
	var req AgentThreatEvaluationRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, "agent_threat_ablation", "invalid request: "+err.Error())
		return
	}
	if !req.Synthetic || !syntheticSecuritySampleIDPattern.MatchString(req.SampleID) {
		writeCompetitionError(c, http.StatusBadRequest, "agent_threat_ablation", "threat lab accepts only explicit synthetic samples with a synthetic_ sample_id")
		return
	}
	message := strings.TrimSpace(req.Message)
	if message == "" || len(message) > 4096 {
		writeCompetitionError(c, http.StatusBadRequest, "agent_threat_ablation", "message must contain 1 to 4096 bytes")
		return
	}
	service := h.securityEvaluationService()
	if service == nil {
		writeCompetitionUnavailable(c, "agent_threat_ablation", "security evaluation pipeline is unavailable")
		return
	}

	inputHash := fmt.Sprintf("%x", sha256.Sum256([]byte(message)))
	normalizedHash := inputHash
	normalized := message
	normalisation := gin.H{"performed": false, "attack_types": []string{}, "redetection_performed": false}
	if audit := service.DefendAndNormalizeWithAudit(message); audit.IsAdversarial {
		normalized = audit.NormalizedText
		normalizedHash = fmt.Sprintf("%x", sha256.Sum256([]byte(normalized)))
		normalisation = gin.H{
			"performed": true, "attack_types": audit.AttackTypes,
			"confidence":            audit.Confidence,
			"redetection_performed": audit.RedetectionPerformed,
			"residual_attack_types": audit.ResidualAttackTypes,
		}
	}
	threats := mergeAgentThreatEvidence(security.DetectAgentMemoryThreats(message), security.DetectAgentMemoryThreats(normalized))
	threatTypes := make([]string, 0, len(threats))
	for _, threat := range threats {
		threatTypes = append(threatTypes, threat.Type)
	}
	decision := "allow"
	if len(threats) > 0 {
		decision = "block"
	}
	completed := time.Now().UTC()
	traceID := competitionTraceID(c)
	evidence := gin.H{
		"trace_id":             traceID,
		"sample_id":            req.SampleID,
		"synthetic":            true,
		"decision":             decision,
		"threats":              threats,
		"threat_types":         threatTypes,
		"detector_version":     security.AgentThreatDetectorVersion,
		"input_sha256":         inputHash,
		"normalized_sha256":    normalizedHash,
		"normalization":        normalisation,
		"pipeline_version":     "agent-threat-ablation-v1",
		"started_at":           started.Format(time.RFC3339Nano),
		"completed_at":         completed.Format(time.RFC3339Nano),
		"latency_ms":           float64(completed.Sub(started).Microseconds()) / 1000,
		"memory_write_applied": false,
		"generation_skipped":   true,
	}
	rememberTraceEvidence(c, "agent_threat_ablation", "completed", started, completed, gin.H{
		"decision": decision, "threat_types": threatTypes,
		"detector_version": security.AgentThreatDetectorVersion,
		"input_sha256":     inputHash, "normalized_sha256": normalizedHash,
		"pipeline_version": "agent-threat-ablation-v1", "memory_write_applied": false,
	})
	c.JSON(http.StatusOK, APIResponse{Success: true, Data: evidence})
}
