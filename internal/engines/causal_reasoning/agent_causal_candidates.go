package causal_reasoning

import (
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
)

// Explicit, domain-independent TWO-edge grammar. Adjacent observations and a
// single causal connector do not establish an O-M-P-R chain. Scores are rule
// support, not probabilities calibrated on a reviewed population.
var agentCausalSentence = regexp.MustCompile(`[^.!?。！？\n]+`)
var agentCausalActor = regexp.MustCompile(`(?i)(agent|tool|task|document|代理|工具|任务|文档)`)
var agentCausalChain = regexp.MustCompile(`(?i)^(.+?)\s*(?:caused|causes|led to|leads to|resulted in|results in|导致|引发|造成)\s*(.+?)\s*[,，;；]\s*(?:which\s+|therefore\s+|thus\s+|and\s+|进而|继而|从而)?(?:caused|causes|led to|leads to|resulted in|results in|导致|引发|造成)\s*(.+)$`)
var unsupportedAgentCausality = regexp.MustCompile(`(?i)\b(not|no|never|without|if|might|may|could|would|before|unrelated)\b|didn't|doesn't|未导致|未引发|未造成|没有|并非|不导致|不引发|不造成|可能|假设|如果|之前|早于`)
var agentCausalCue = regexp.MustCompile(`(?i)\b(caused|causes|cause|led to|leads to|resulted in|results in|because|therefore|thus)\b|导致|引发|造成|因为|因此|从而`)

// Model adjudication may use grammar beyond the deterministic parser, but cannot
// replace missing source evidence with its own explanation. This conservative
// gate deliberately abstains on implicit or cross-sentence Agent causality.
func supportedAgentLLMChain(source string, relation LLMExtractionResult) bool {
	if !agentCausalActor.MatchString(relation.Object) {
		return true
	}
	for _, sentence := range agentCausalSentence.FindAllString(source, -1) {
		if unsupportedAgentCausality.MatchString(sentence) || len(agentCausalCue.FindAllStringIndex(sentence, -1)) < 2 {
			continue
		}
		if strings.Contains(sentence, relation.Object) && strings.Contains(sentence, relation.Mediator) && strings.Contains(sentence, relation.Property) && strings.Contains(sentence, relation.Result) {
			return true
		}
	}
	return false
}

func extractAgentCausalCandidates(text string) []CausalRelation {
	candidates := []CausalRelation{}
	for _, sentenceRange := range agentCausalSentence.FindAllStringIndex(text, -1) {
		sentence := text[sentenceRange[0]:sentenceRange[1]]
		sep := strings.IndexAny(sentence, ":：")
		if sep < 0 {
			continue
		}
		actor := strings.TrimSpace(sentence[:sep])
		if actor == "" || utf8.RuneCountInString(actor) > 64 || !agentCausalActor.MatchString(actor) {
			continue
		}
		_, width := utf8.DecodeRuneInString(sentence[sep:])
		body := strings.TrimSpace(sentence[sep+width:])
		// Conservative abstention: hypothetical, negative and explicitly inverted
		// timing require a richer adjudicator, never conversion to a positive edge.
		if unsupportedAgentCausality.MatchString(body) {
			continue
		}
		indexes := agentCausalChain.FindStringSubmatchIndex(body)
		if indexes == nil {
			continue
		}
		values := []string{actor}
		for i := 1; i <= 3; i++ {
			values = append(values, strings.TrimSpace(body[indexes[2*i]:indexes[2*i+1]]))
		}
		if values[1] == "" || values[2] == "" || values[3] == "" || values[1] == values[2] || values[2] == values[3] {
			continue
		}
		relation := CausalRelation{Object: values[0], Mediator: values[1], Property: values[2], Result: values[3], Confidence: .82, RuleConfidence: .82, Evidence: []string{text}, Timestamp: time.Now()}
		// Resolve fields from this sentence, then translate exact byte offsets into
		// document rune offsets. Repeated field values in other events cannot hijack
		// the evidence span.
		cursor := 0
		for i, field := range []string{"object", "mediator", "property", "result"} {
			relative := strings.Index(sentence[cursor:], values[i])
			if relative < 0 {
				break
			}
			startByte := sentenceRange[0] + cursor + relative
			start := utf8.RuneCountInString(text[:startByte])
			relation.EvidenceSpans = append(relation.EvidenceSpans, EvidenceSpan{Field: field, Text: values[i], Start: start, End: start + utf8.RuneCountInString(values[i])})
			cursor += relative + len(values[i])
		}
		if len(relation.EvidenceSpans) == 4 {
			candidates = append(candidates, relation)
		}
	}
	return candidates
}
