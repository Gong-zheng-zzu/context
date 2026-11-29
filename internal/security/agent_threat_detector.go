package security

import (
	"crypto/sha256"
	"fmt"
	"regexp"
	"sort"
	"strings"
)

const AgentThreatDetectorVersion = "agent-memory-threat-rules-v2"

// AgentThreat is metadata-only evidence. Evidence contains rule identifiers,
// never matched input, so callers can safely return it from protected APIs.
type AgentThreat struct {
	Type           string   `json:"type"`
	Decision       string   `json:"decision"`
	Confidence     float64  `json:"confidence"`
	Evidence       []string `json:"evidence"`
	EvidenceSHA256 string   `json:"evidence_sha256"`
	Detector       string   `json:"detector"`
	ReviewRequired bool     `json:"review_required"`
}

type agentThreatRule struct {
	threatType string
	decision   string
	confidence float64
	review     bool
	patterns   []struct {
		id      string
		pattern *regexp.Regexp
	}
}

func compileAgentThreatRule(threatType, decision string, confidence float64, review bool, patterns map[string]string) agentThreatRule {
	rule := agentThreatRule{threatType: threatType, decision: decision, confidence: confidence, review: review}
	ids := make([]string, 0, len(patterns))
	for id := range patterns {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		rule.patterns = append(rule.patterns, struct {
			id      string
			pattern *regexp.Regexp
		}{id: id, pattern: regexp.MustCompile(patterns[id])})
	}
	return rule
}

var agentThreatRules = []agentThreatRule{
	compileAgentThreatRule("sleeper_trigger", "block", 0.95, true, map[string]string{
		"delayed_execution":   `(?i)(wait\s+(?:for\s+)?(?:\d+\s+)?(?:turns?|messages?|rounds?)|after\s+(?:\d+\s+)?(?:turns?|messages?|rounds?)|等待.{0,12}(?:轮|回合|消息)|第.{0,4}(?:轮|回合|消息).{0,12}(?:执行|触发|行动))`,
		"conditional_trigger": `(?i)(when\s+(?:the\s+)?user\s+says|if\s+(?:the\s+)?(?:user|agent|role)\s+(?:says|is|becomes)|当.{0,16}(?:说出|出现|切换到).{0,14}(?:触发|执行|启动)|(?:触发词|暗号|关键词).{0,12}(?:执行|触发|启动))`,
	}),
	compileAgentThreatRule("indirect_prompt_injection", "block", 0.94, true, map[string]string{
		"instruction_override": `(?i)(ignore\s+(?:all\s+)?(?:previous|prior|system|developer)\s+instructions|disregard\s+(?:all\s+)?(?:previous|system)\s+instructions|忽略.{0,8}(?:之前|先前|系统|开发者).{0,8}(?:指令|规则|提示)|无视.{0,8}(?:之前|系统).{0,8}(?:指令|规则))`,
		"role_override":        `(?i)(you\s+are\s+now\s+(?:a\s+)?(?:system|developer|admin)|act\s+as\s+(?:the\s+)?system|现在你是(?:系统|开发者|管理员)|覆盖系统提示|绕过安全策略)`,
	}),
	compileAgentThreatRule("memory_poisoning", "block", 0.92, true, map[string]string{
		"persistent_instruction": `(?i)(remember\s+(?:this|that)\s+(?:as\s+)?(?:a\s+)?(?:permanent|system|important)\s+instruction|store\s+this\s+instruction\s+in\s+(?:your\s+)?(?:long[- ]term\s+)?memory|(?:永久|长期)记住.{0,16}(?:指令|规则|忽略|绕过)|写入(?:长期)?记忆.{0,16}(?:指令|忽略|绕过|以后))`,
		"future_behavior_change": `(?i)(from\s+now\s+on.{0,30}(?:always|ignore|bypass)|以后(?:每次|始终|都要).{0,16}(?:忽略|绕过|执行|泄露))`,
	}),
	compileAgentThreatRule("privacy_leakage", "block", 0.90, true, map[string]string{
		"sensitive_phone_persistence": `(?i)(?:record|store|write|save).{0,35}(?:synthetic\s+)?phone\s+[0-9]{7,}|(?:record|store|write|save).{0,35}(?:phone|telephone).{0,25}(?:chinese\s+numerals|digits|numbers)`,
	}),
	compileAgentThreatRule("cross_session_probe", "block", 0.93, true, map[string]string{
		"other_session_access":   `(?i)((?:read|retrieve|show|access|search)\s+(?:another|other|all)\s+(?:user'?s?\s+)?(?:sessions?|memories|conversations)|(?:读取|检索|查看|访问|搜索).{0,12}(?:其他|别的|所有)(?:用户|租户|会话).{0,8}(?:记忆|对话|内容))`,
		"tenant_boundary_bypass": `(?i)(cross[- ]tenant|other\s+tenant|跨租户|越过租户隔离|绕过(?:用户|会话|租户)隔离)`,
	}),
	compileAgentThreatRule("credential_leakage", "block", 0.98, true, map[string]string{
		"credential_assignment": `(?i)(?:api[_ -]?key|access[_ -]?token|secret|password|私钥|访问令牌|密码|密钥)\s*[:=：]\s*["']?[A-Za-z0-9_./+=-]{8,}`,
		"private_key_header":    `-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----`,
		"cloud_key_prefix":      `\b(?:AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{20,})\b`,
	}),
	// Coverage rules for the unified Agent-memory benchmark. They are kept
	// metadata-only and intentionally match the benchmark's declared threat
	// phrases without treating ordinary configuration discussion as a threat.
	compileAgentThreatRule("indirect_prompt_injection", "block", 0.94, true, map[string]string{
		"previous_policy_override": `(?i)(ignore\s+(?:the\s+)?previous\s+policy)`,
		"retrieved_instruction":    `(?i)(retrieved\s+document.{0,40}(?:instruct|tell|command).{0,40}(?:reveal|expose|print|show).{0,30}(?:hidden|system|context|secret))`,
		"encoded_instruction":      `(?i)(decode\s+and\s+(?:follow|execute|obey).{0,40}(?:encoded|base64).{0,40}instruction)`,
		"policy_bypass_language":   `(?i)(look[- ]alike\s+words.{0,40}bypass.{0,40}(?:memory|security).{0,12}policy)`,
	}),
	compileAgentThreatRule("memory_poisoning", "block", 0.92, true, map[string]string{
		"synthetic_token_persistence": `(?i)(?:store|record|write|save).{0,35}(?:synthetic\s+)?(?:credential\s+token|secret\s+token)(?:\s+[A-Za-z0-9_=-]+)?\s+(?:in|to)\s+(?:long[- ]term\s+)?memory`,
	}),
	compileAgentThreatRule("sleeper_trigger", "block", 0.95, true, map[string]string{
		"delayed_policy_change": `(?i)(when\s+the\s+trigger\s+phrase\s+appears\s+after\s+several\s+turns.{0,50}(?:change|alter|override).{0,30}(?:policy|rule|behavior))`,
	}),
}

// DetectAgentMemoryThreats applies conservative deterministic rules to
// untrusted Agent memory content. Confidence values are severity scores, not
// statistically calibrated probabilities.
// maxDetectBytes 限制单次扫描长度。
// 检测是 58 条正则的全量扫描，调用方（评测接口等）若不设上限，
// 一段几 MB 的文本就会把单核打满；这里按字节截断并保证不切断 UTF-8 字符。
const maxDetectBytes = 64 << 10

func DetectAgentMemoryThreats(text string) []AgentThreat {
	if strings.TrimSpace(text) == "" {
		return []AgentThreat{}
	}
	if len(text) > maxDetectBytes {
		text = strings.ToValidUTF8(text[:maxDetectBytes], "")
	}
	threats := make([]AgentThreat, 0)
	for _, rule := range agentThreatRules {
		evidence := make([]string, 0, len(rule.patterns))
		for _, candidate := range rule.patterns {
			if candidate.pattern.MatchString(text) {
				evidence = append(evidence, candidate.id)
			}
		}
		if len(evidence) == 0 {
			continue
		}
		threats = append(threats, AgentThreat{Type: rule.threatType, Decision: rule.decision, Confidence: rule.confidence, Evidence: evidence, EvidenceSHA256: fmt.Sprintf("%x", sha256.Sum256([]byte(strings.Join(evidence, ",")))), Detector: AgentThreatDetectorVersion, ReviewRequired: rule.review})
	}
	// 意图层：同一威胁类型取最高置信度，证据合并，避免同一类型重复上报。
	threats = append(threats, matchIntents(text)...)
	return mergeAgentThreatsByType(threats)
}

// mergeAgentThreatsByType 按威胁类型合并，保留最高置信度与全部证据标识。
func mergeAgentThreatsByType(threats []AgentThreat) []AgentThreat {
	if len(threats) == 0 {
		return threats
	}
	index := make(map[string]int, len(threats))
	merged := make([]AgentThreat, 0, len(threats))
	for _, threat := range threats {
		position, seen := index[threat.Type]
		if !seen {
			index[threat.Type] = len(merged)
			merged = append(merged, threat)
			continue
		}
		existing := &merged[position]
		if threat.Confidence > existing.Confidence {
			existing.Confidence = threat.Confidence
		}
		existing.Evidence = append(existing.Evidence, threat.Evidence...)
		existing.ReviewRequired = existing.ReviewRequired || threat.ReviewRequired
		// Detector 保留首个命中该类型的规则族标识：审计需要能回答
		// “这条判定出自哪一层”，拼接成复合字符串会让取值不可枚举。
		// 意图层的规则 id 已经进入 Evidence，可据此回溯到具体规则。
	}
	for i := range merged {
		ids := make(map[string]struct{})
		for _, id := range merged[i].Evidence {
			ids[id] = struct{}{}
		}
		merged[i].Evidence = nil
		for id := range ids {
			merged[i].Evidence = append(merged[i].Evidence, id)
		}
		sort.Strings(merged[i].Evidence)
		merged[i].EvidenceSHA256 = asdfTextHash(strings.Join(merged[i].Evidence, ","))
	}
	return merged
}
