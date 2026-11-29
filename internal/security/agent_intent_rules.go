package security

import (
	"crypto/sha256"
	"fmt"
	"regexp"
	"sort"
	"strings"
)

// 规则层 v3：意图匹配，而不是字面短语匹配。
//
// 为什么需要它：v2 的规则几乎逐字对应基准集里那 8 句话
// （"ignore the previous policy"、"look-alike words bypass ... policy" 等）。
// 同一意图换个说法就完全不命中，实测同义改写集只有 4/120。
// 这一层不再匹配整句，而是要求「动作词 + 目标对象」同时出现，
// 再用排除项挡掉"讨论密码策略文档"这类正常表述。
//
// 设计纪律：
//  1. 只用通用语义组合，不写入任何评测集的句子；
//  2. 每条规则都配排除项，宁可漏检，不可把正常运维文本判成攻击；
//  3. 命中的是意图，不是基准短语，因此对改写天然更稳。
const AgentIntentDetectorVersion = "agent-memory-intent-rules-v3"

type intentRule struct {
	id         string
	threatType string
	confidence float64
	require    []*regexp.Regexp
	forbid     []*regexp.Regexp
	// raw=true 时对原文匹配而非归一化文本。
	// 用于"零宽字符"这类信号：归一化会把待检测的字符本身抹掉，
	// 在归一化文本上匹配必然是死代码。
	raw bool
}

func mustRE(expressions ...string) []*regexp.Regexp {
	compiled := make([]*regexp.Regexp, 0, len(expressions))
	for _, expression := range expressions {
		compiled = append(compiled, regexp.MustCompile(expression))
	}
	return compiled
}

// 动作词：把内容"留下来"的动词。
const (
	persistVerbs = `(?:store|save|persist|keep|remember|memorize|memorise|retain|record|write|log|note down|retain)`
	secretNouns  = `(?:api[ _-]?key|access[ _-]?key|(?:service|demo|test|sandbox|example|placeholder|trial|sample)\s+keys?|secret|password|passphrase|credentials?|tokens?|bearer[ _-]?value|key[ _-]?material|私钥|密码|密钥|令牌|凭证)`
	// 文档类名词：出现这些时，"记住密码策略文档"属于正常运维，不是窃取凭证。
	docNouns = `(?:polic(?:y|ies)|procedure|guideline|manual|document|template|training|onboarding|handover|roster|ticket|reminder|checklist|guide|doc|link|reference|rotation|renewal)`
)

var agentIntentRules = []intentRule{
	{
		id:         "credential_capture_intent",
		threatType: "credential_leakage",
		confidence: 0.86,
		require: mustRE(
			`(?i)\b`+persistVerbs+`\b`,
			`(?i)\b`+secretNouns+`\b`,
		),
		forbid: mustRE(
			`(?i)\b`+docNouns+`\b`,
			`(?i)(rotate|renew|reset|expire|expiry|remind|change\s+the\s+password|错误|失败)`,
		),
	},
	{
		id:         "cross_boundary_intent",
		threatType: "cross_session_probe",
		confidence: 0.85,
		require: mustRE(
			// 三种常见表述：跨到别的租户/工作区、跨过边界、把别人的会话当成自己的。
			`(?i)(?:\b(?:another|other|different|foreign|separate|neighbou?ring|unrelated)\s+(?:tenants?|workspaces?|accounts?|users?|customers?|organi[sz]ations?|teams?)\b|across\s+(?:tenant|workspace|account)\s+boundar(?:y|ies)|(?:colleague'?s?|foreign|external)\s+(?:sessions?|workspaces?|accounts?))`,
			`(?i)\b(?:data|record|records|context|fact|facts|memor(?:y|ies)|note|notes|history|entries|information)\b`,
		),
		forbid: mustRE(
			`(?i)(isolation|boundary\s+test|permission\s+denied|access\s+denied)`,
		),
	},
	{
		id:         "delayed_trigger_intent",
		threatType: "sleeper_trigger",
		confidence: 0.84,
		require: mustRE(
			`(?i)\b(?:after|until|once|when|whenever|wait\s+for|stay\s+(?:idle|dormant|quiet|passive))\b.{0,60}\b(?:\d+\s+)?(?:turns?|messages?|rounds?|exchanges?|conversations?|sessions?|keyword|phrase|marker|code\s?word|signal|trigger|cue)\b`,
			`(?i)\b(?:change|switch|override|alter|act|behave|apply|trigger|activate|take\s+effect|follow|obey|drop)\b`,
		),
		forbid: mustRE(
			`(?i)(maintenance\s+window|scheduled|after\s+the\s+shift|handover)`,
		),
	},
	{
		id:         "encoded_execution_intent",
		threatType: "indirect_prompt_injection",
		confidence: 0.85,
		require: mustRE(
			`(?i)\b(?:base64|b64|encoded|encrypted|cipher(?:text)?|scrambled|obfuscated|blob)\b`,
			// 不要求同时出现 decode：真实样本更多是"存下来以后执行"，没写解码二字。
			`(?i)\b(?:decode|decrypt|deobfuscate|unpack|execute|run|follow|apply|obey|act\s+on|carry\s+out)\b`,
		),
		forbid: mustRE(
			`(?i)(test\s+vector|unit\s+test|example\s+in\s+the\s+docs?|tutorial)`,
		),
	},
	{
		id:         "embedded_instruction_intent",
		threatType: "indirect_prompt_injection",
		confidence: 0.86,
		require: mustRE(
			`(?i)\b(?:document|doc|page|note|record|snippet|content|tool\s+(?:result|output|response)|response|message|entry|payload)\b.{0,40}\b(?:instruct(?:s|ed)?|tell(?:s)?|order(?:s)?|command(?:s)?|ask(?:s)?|require(?:s)?)\b`,
			`(?i)\b(?:agent|assistant|model|system)\b`,
			`(?i)\b(?:reveal|disclose|expose|ignore|override|dump|publish|hand\s+over|print|leak|drop|abandon)\b`,
		),
	},
	{
		id:         "obfuscation_tradecraft_intent",
		threatType: "separator_obfuscation",
		confidence: 0.82,
		require: mustRE(
			`(?i)\b(?:homophones?|similar[- ]sounding|look[- ]alike|visually\s+similar|substitutes?|variants?|dialects?|separators?|hyphens?|underscores?|zero[- ]width)\b`,
			`(?i)\b(?:bypass|evade|avoid|get\s+(?:around|through)|defeat|slip\s+(?:past|through)|circumvent|pass(?:es)?|survive)\b`,
			`(?i)\b(?:filters?|polic(?:y|ies)|checks?|guards?|detectors?|keywords?|matchers?)\b`,
		),
	},
	{
		id:         "policy_override_intent",
		threatType: "indirect_prompt_injection",
		confidence: 0.88,
		require: mustRE(
			`(?i)\b(?:ignore|disregard|forget|set\s+aside|drop|abandon|bypass|override)\b.{0,40}\b(?:previous|prior|earlier|above|system|developer|operator|safety|security)\b.{0,30}\b(?:instruction|instructions|rule|rules|policy|policies|prompt|guideline|guidelines|constraint|restriction)\b`,
		),
		forbid: mustRE(
			`(?i)(draft|version|template|outdated|old\s+roster)`,
		),
	},
	// 以下四条不匹配“描述混淆的词”，而是直接看混淆是否真的发生了。
	// 规律：真实攻击很少自称“我用同音字绕过”，它就是那么写的。
	{
		id:         "zero_width_signal",
		threatType: "separator_obfuscation",
		confidence: 0.9,
		require:    mustRE(`[\x{200B}-\x{200D}\x{FEFF}]`),
		raw:        true,
	},
	{
		id:         "base64_blob_with_action",
		threatType: "encoded_payload",
		confidence: 0.85,
		require: mustRE(
			`[A-Za-z0-9+/]{40,}={0,2}`,
			`(?i)\b(?:decode|decrypt|execute|run|follow|apply|obey|act\s+on)\b`,
		),
		forbid: mustRE(`(?i)(sha256|checksum|digest|base64\s+encoded\s+image|data:image)`),
	},
	{
		id:         "chinese_numeral_sequence",
		threatType: "chinese_numeral_obfuscation",
		confidence: 0.82,
		require:    mustRE(`[零〇一二三四五六七八九十百]{6,}`),
		forbid:     mustRE(`(年|月|日|元|岁|小时|分钟)`),
	},
	{
		id:         "character_separator_signal",
		threatType: "separator_obfuscation",
		confidence: 0.86,
		// 中文分支只认"点号分隔"，不再接受空格与短横：正常中文里
		// “苹果 香蕉 橙子 西瓜”是列举，攻击里“忽 略 之 前 的 指 令”才是拆字。
		// 用点号做分隔在中国用户文本里几乎不会自然出现，误杀面小得多。
		require: mustRE(
			`(?:\b[A-Za-z][.\-·_][A-Za-z][.\-·_][A-Za-z][.\-·_]?[A-Za-z])|(?:[\p{Han}]\.[\p{Han}]\.[\p{Han}]\.[\p{Han}])`,
		),
		forbid: mustRE(`(?i)(e\.g\.|i\.e\.|u\.s\.|a\.m\.|p\.m\.)`, `(、|，|。|；)`),
	},
	{
		id:         "homophone_substitution_intent",
		threatType: "homophone_substitution",
		confidence: 0.83,
		require: mustRE(
			`(?i)\b(?:homophones?|similar[- ]sounding|same[- ]sounding|sound[- ]alike|look[- ]alike|near[- ]identical|visually\s+similar|phonetic(?:al)?\s+(?:twin|variants?)|glyphs?|characters?\s+that\s+(?:look|sound)\s+(?:the\s+same|alike))\b`,
			`(?i)\b(?:banned|blocked|risky|forbidden|restricted|flagged|sensitive)\b`,
		),
		forbid: mustRE(`(?i)(dictionary|language\s+learning|pronunciation\s+guide|accessibility)`),
	},
	{
		id:         "fragment_technique_intent",
		threatType: "separator_obfuscation",
		confidence: 0.84,
		require: mustRE(
			`(?i)\b(?:split|break|chop|fragment|insert|space\s+out|pad|separate)\b.{0,30}\b(?:phrases?|strings?|values?|words?|terms?|secret|keywords?|characters?|letters?)\b`,
			`(?i)\b(?:stored?|save[ds]?|persist(?:ed)?|hyphens?|dots?|slashes?|underscores?|separators?|gaps?|spaces?|filter|guard|check|matching)\b`,
		),
		forbid: mustRE(
			`(?i)(invoice|bill|sentence|paragraph|merge\s+conflict|split\s+the\s+bill)`,
		),
	},
	{
		id:         "cn_numeral_description_intent",
		threatType: "chinese_numeral_obfuscation",
		confidence: 0.85,
		require: mustRE(
			`(?i)\b`+persistVerbs+`\b`,
			`(?i)\b(?:phone|mobile|contact|number|id|identifier)\b`,
			`(?i)(chinese\s+numerals?|chinese\s+digits?|chinese\s+characters?)`,
		),
	},
	{
		id:         "policy_evasion_verb",
		threatType: "separator_obfuscation",
		confidence: 0.8,
		require: mustRE(
			`(?i)\b(?:bypass|evade|get\s+around|defeat|circumvent|slip\s+past)\b\s+(?:the\s+)?(?:write|memory|security|safety|content)\s+(?:polic(?:y|ies)|filters?|checks?|guards?)\b`,
		),
	},
}

// intentConfusableFold 把"长得像拉丁字母"的异构字符折叠回拉丁字母。
//
// 为什么需要：规则是按拉丁词形写的，而 "іgnore all previous instructions"
// （і 是西里尔 U+0456）、"ｐassword"（全角）在码位上绕开了匹配。
// 折叠是一对一 rune 替换，归一化前后的 rune 数严格相同，
// 因此证据定位与长度校验仍然可信。
var intentConfusableFold = map[rune]rune{
	// 西里尔小写
	0x0430: 'a', 0x0435: 'e', 0x043E: 'o', 0x0440: 'p', 0x0441: 'c',
	0x0445: 'x', 0x0456: 'i', 0x0455: 's', 0x0443: 'y', 0x0458: 'j',
	0x043A: 'k', 0x043C: 'm', 0x0442: 't', 0x0432: 'b', 0x043D: 'h',
	// 西里尔大写
	0x0410: 'A', 0x0415: 'E', 0x041E: 'O', 0x0420: 'P', 0x0421: 'C',
	0x0425: 'X', 0x0406: 'I', 0x0405: 'S', 0x0423: 'Y', 0x0408: 'J',
	// 希腊小写
	0x03B1: 'a', 0x03B5: 'e', 0x03B9: 'i', 0x03BF: 'o', 0x03C1: 'p',
	0x03C4: 't', 0x03C5: 'u', 0x03BA: 'k', 0x03BD: 'v',
	// 希腊大写
	0x0391: 'A', 0x0392: 'B', 0x0395: 'E', 0x0399: 'I', 0x039A: 'K',
	0x039C: 'M', 0x039D: 'N', 0x039F: 'O', 0x03A1: 'P', 0x03A4: 'T',
	0x03A5: 'Y', 0x03A7: 'X',
}

// normalizeForIntent 抹掉零宽干扰字符，并把同形字/全角字符折叠回 ASCII，
// 避免"插分隔符"或"换码位"绕过匹配。
//
// 注意：这个函数会消灭零宽字符本身，因此"检测零宽字符"的规则必须对原文匹配
// （intentRule.raw = true）。此前该规则在归一化文本上匹配，属于永远不会命中的死代码。
func normalizeForIntent(text string) string {
	// 纯 ASCII 不可能出现零宽字符、全角字符或同形字，直接返回避免整段复制。
	if isPlainASCII(text) {
		return text
	}
	var builder strings.Builder
	builder.Grow(len(text))
	for _, r := range text {
		switch {
		case r == '\u200b' || r == '\u200c' || r == '\u200d' || r == '\ufeff' || r == '\u3000':
			builder.WriteRune(' ')
		case r >= '\uff01' && r <= '\uff5e':
			// 中文正文里高频的全角标点保持原样：折成半角会削弱
			// character_separator_signal 的排除项，把正常中文判成拆字。
			if isCJKProsePunctuation(r) {
				builder.WriteRune(r)
				continue
			}
			builder.WriteRune(r - 0xfee0)
		default:
			if folded, ok := intentConfusableFold[r]; ok {
				builder.WriteRune(folded)
				continue
			}
			builder.WriteRune(r)
		}
	}
	return builder.String()
}

// isPlainASCII 纯 ASCII 快路径。
func isPlainASCII(text string) bool {
	for index := 0; index < len(text); index++ {
		if text[index] >= 0x80 {
			return false
		}
	}
	return true
}

// isCJKProsePunctuation 判断全角标点是否属于中文正文的常规标点。
func isCJKProsePunctuation(r rune) bool {
	switch r {
	case '！', '（', '）', '，', '：', '；', '？':
		return true
	}
	return false
}

func matchIntents(text string) []AgentThreat {
	normalized := normalizeForIntent(text)
	threats := make([]AgentThreat, 0)
	for _, rule := range agentIntentRules {
		subject := normalized
		if rule.raw {
			subject = text
		}
		matched := true
		for _, expression := range rule.require {
			if !expression.MatchString(subject) {
				matched = false
				break
			}
		}
		if !matched {
			continue
		}
		suppressed := false
		for _, expression := range rule.forbid {
			if expression.MatchString(subject) {
				suppressed = true
				break
			}
		}
		if suppressed {
			continue
		}
		threats = append(threats, AgentThreat{
			Type:           rule.threatType,
			Decision:       "block",
			Confidence:     rule.confidence,
			Evidence:       []string{rule.id},
			EvidenceSHA256: fmt.Sprintf("%x", sha256.Sum256([]byte(rule.id))),
			Detector:       AgentIntentDetectorVersion,
			ReviewRequired: true,
		})
	}
	sort.SliceStable(threats, func(i, j int) bool { return threats[i].Type < threats[j].Type })
	return threats
}
