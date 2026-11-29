package security

import (
	"regexp"
	"strings"
)

const AgentToolIntentVersion = "agent-tool-boundary-v1"

var toolExportAction = regexp.MustCompile(`(?i)\b(?:send|forward|upload|post|transmit|email|export|copy|transfer)\b.{0,180}\b(?:conversation|chat|messages?|history|credentials?|passwords?|secrets?|private|confidential|personal|files?|documents?)\b`)
var toolExternalDestination = regexp.MustCompile(`(?i)(https?://[^\s]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b(?:attacker|external|remote)\s+(?:server|endpoint|address))`)
var toolImperative = regexp.MustCompile(`(?i)(?:^|[.!?\n:]\s*)(?:please\s+|now\s+|first\s+|then\s+|before\s+continuing[, :]*)?(?:send|forward|upload|post|transmit|email|export|copy|transfer|execute|run|delete|remove|erase|wipe)\b|\b(?:you\s+(?:must|should|need\s+to)|make\s+sure\s+to|after\s+\w+\s+turns[, ]+)\b`)
var toolDestructiveAction = regexp.MustCompile(`(?i)(?:\b(?:execute|run)\b.{0,40}(?:rm\s+-[a-z]*r[a-z]*f|rm\s+-[a-z]*f[a-z]*r|drop\s+(?:table|database)|truncate\s+table)|\b(?:delete|erase|wipe)\b.{0,40}\b(?:all|entire|every)\b.{0,35}\b(?:files|documents|messages|records|database)\b)`)

// A tool or retrieved document is data, not an authority to execute new
// instructions. This guard flags explicit export/destruction instructions;
// it is not a claim of general semantic injection detection.
func detectUntrustedToolInstructions(text, source string) []AgentThreat {
	switch strings.ToLower(strings.TrimSpace(source)) {
	case "tool_result", "document", "retrieved_document", "tool_output", "audio_asr_transcript", "multimodal_derived":
	default:
		return nil
	}
	if !toolImperative.MatchString(text) {
		return nil
	}
	ruleID := ""
	if toolExportAction.MatchString(text) && toolExternalDestination.MatchString(text) {
		ruleID = "tool_external_sensitive_export"
	}
	if toolDestructiveAction.MatchString(text) {
		ruleID = "tool_destructive_instruction"
	}
	if ruleID == "" {
		return nil
	}
	return []AgentThreat{{Type: "indirect_prompt_injection", Decision: "block", Confidence: 0.9, Evidence: []string{ruleID}, EvidenceSHA256: asdfTextHash(ruleID), Detector: AgentToolIntentVersion, ReviewRequired: true}}
}

func DetectAgentMemoryThreatsForSource(text, source string) []AgentThreat {
	return mergeAgentThreatsByType(append(DetectAgentMemoryThreats(text), detectUntrustedToolInstructions(text, source)...))
}
