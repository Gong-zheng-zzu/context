package causal_reasoning

import (
	"fmt"
	"os"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// PMICalculatorInterface PMI计算器接口(用于依赖注入和测试Mock)
type PMICalculatorInterface interface {
	CalculatePMI(entityA, entityB string) *PMIScore
}

// SpuriousPattern 伪因果模式定义
// 描述已知的伪因果关联,用于过滤"地面湿滑→摔倒"等非直接因果关系
type SpuriousPattern struct {
	Cause      string   `yaml:"cause"`      // 表面原因 (如"地面湿滑")
	Effect     string   `yaml:"effect"`     // 表面结果 (如"摔倒")
	Mediator   string   `yaml:"mediator"`   // 中介变量 (如"行走困难")
	Confidence float64  `yaml:"confidence"` // 伪因果置信度 [0,1]
	Reason     string   `yaml:"reason"`     // 过滤原因说明
	Keywords   []string `yaml:"keywords"`   // 匹配关键词 (可选)
}

// SpuriousPatternLibrary 伪因果模式库
type SpuriousPatternLibrary struct {
	Version  string             `yaml:"version"`
	Domain   string             `yaml:"domain"`
	Patterns []SpuriousPattern  `yaml:"patterns"`
}

// SpuriousFilter 伪因果过滤器
// 实现PPT中的"中介推断纠偏"技术,消除"地面湿滑→摔倒"类伪因果关联
type SpuriousFilter struct {
	patterns    map[string][]SpuriousPattern // 按 cause 索引的模式库
	pmiCalc     PMICalculatorInterface       // PMI计算器接口
	minPMI      float64                      // 最小PMI阈值 (默认0.3)
	minCoOccur  int                          // 最小共现次数 (默认2)
	enabledRules []string                    // 启用的过滤规则
}

// FilterResult 过滤结果
type FilterResult struct {
	Original       []CausalRelation
	Filtered       []CausalRelation
	Spurious       []CausalRelation
	FilteredCount  int
	FilterReasons  map[string]int  // 过滤原因统计
}

// NewSpuriousFilter 创建伪因果过滤器
func NewSpuriousFilter(patternFile string, pmiCalc PMICalculatorInterface) (*SpuriousFilter, error) {
	patterns, err := loadPatternsFromYAML(patternFile)
	if err != nil {
		return nil, fmt.Errorf("加载伪因果模式库失败: %w", err)
	}

	// 按 cause 建立索引
	patternIndex := make(map[string][]SpuriousPattern)
	for _, pattern := range patterns {
		key := normalizeKey(pattern.Cause)
		patternIndex[key] = append(patternIndex[key], pattern)
	}

	return &SpuriousFilter{
		patterns:    patternIndex,
		pmiCalc:     pmiCalc,
		minPMI:      0.3,  // 默认PMI阈值
		minCoOccur:  2,    // 默认最小共现次数
		enabledRules: []string{"pmi", "pattern", "temporal"}, // 默认启用所有规则
	}, nil
}

// SetMinPMI 设置最小PMI阈值
func (sf *SpuriousFilter) SetMinPMI(threshold float64) {
	sf.minPMI = threshold
}

// SetMinCoOccur 设置最小共现次数
func (sf *SpuriousFilter) SetMinCoOccur(count int) {
	sf.minCoOccur = count
}

// FilterSpurious 过滤伪因果关系
// 这是PPT中"中介推断纠偏"的核心实现
func (sf *SpuriousFilter) FilterSpurious(relations []CausalRelation) *FilterResult {
	return sf.FilterSpuriousWithPolicy(relations, false)
}

// FilterSpuriousWithPolicy 允许调用方声明关系来源：ruleVerifiedOnly=true 表示
// 这些关系由确定性规则/校验器产出，PMI 语料冷启动不能作为否决依据。
func (sf *SpuriousFilter) FilterSpuriousWithPolicy(relations []CausalRelation, ruleVerifiedOnly bool) *FilterResult {
	result := &FilterResult{
		Original:      relations,
		Filtered:      make([]CausalRelation, 0),
		Spurious:      make([]CausalRelation, 0),
		FilterReasons: make(map[string]int),
	}

	for _, rel := range relations {
		isSpurious, reason := sf.isSpurious(rel, ruleVerifiedOnly)
		if isSpurious {
			// 标记为伪因果,不加入最终结果
			rel.Quality = &RelationQuality{
				TupleValid:       false,
				ReviewRequired:   true,
				ConfidenceLevel:  "spurious_filtered",
				ValidationErrors: []string{reason},
			}
			result.Spurious = append(result.Spurious, rel)
			result.FilterReasons[reason]++
		} else {
			// 通过过滤,加入结果
			result.Filtered = append(result.Filtered, rel)
		}
	}

	result.FilteredCount = len(result.Spurious)
	return result
}

// isSpurious 判断是否为伪因果关系
// 使用三种策略: PMI阈值 + 模式库匹配 + 时序逻辑
func (sf *SpuriousFilter) isSpurious(rel CausalRelation, ruleVerifiedOnly bool) (bool, string) {
	// 规则引擎已验证的关系不参与 PMI 否决：PMI 依赖语料共现，冷启动时恒为 0，
	// 若一并过滤会把所有“规则命中”的正例误判为伪因果。模式库与时序检查仍然生效。
	ruleVerified := ruleVerifiedOnly || rel.RuleConfidence >= 0.8 || len(rel.RuleMatches) > 0

	// 策略1: 检查PMI阈值 (低PMI → 弱相关 → 可能是伪因果)
	if !ruleVerified && sf.isRuleEnabled("pmi") && sf.pmiCalc != nil {
		if isLowPMI, reason := sf.checkPMIThreshold(rel); isLowPMI {
			return true, reason
		}
	}

	// 策略2: 检查伪因果模式库 (命中已知伪因果模式)
	if sf.isRuleEnabled("pattern") {
		if matched, reason := sf.matchSpuriousPattern(rel); matched {
			return true, reason
		}
	}

	// 策略3: 检查时序逻辑 (因必须在果之前)
	if sf.isRuleEnabled("temporal") {
		if invalid, reason := sf.checkTemporalOrder(rel); invalid {
			return true, reason
		}
	}

	return false, ""
}

// checkPMIThreshold 检查PMI阈值
func (sf *SpuriousFilter) checkPMIThreshold(rel CausalRelation) (bool, string) {
	// 从 O-M-P-R 四元组中提取关键实体对
	// 检查 Mediator-Result 的PMI (中介和结果的共现强度)
	if rel.Mediator != "" && rel.Result != "" {
		pmiScore := sf.pmiCalc.CalculatePMI(rel.Mediator, rel.Result)
		if pmiScore == nil {
			return false, ""
		}

		// PMI低表示弱统计关联,应过滤
		// 无论共现次数多少,低PMI都是伪因果信号
		if pmiScore.PMI < sf.minPMI {
			return true, fmt.Sprintf("低PMI关联(PMI=%.3f < %.3f, 共现=%d)",
				pmiScore.PMI, sf.minPMI, pmiScore.CoOccur)
		}
	}

	return false, ""
}

// matchSpuriousPattern 匹配伪因果模式库
func (sf *SpuriousFilter) matchSpuriousPattern(rel CausalRelation) (bool, string) {
	// 检查 Mediator (中介因素) 是否命中已知伪因果模式
	mediatorKey := normalizeKey(rel.Mediator)

	if patterns, exists := sf.patterns[mediatorKey]; exists {
		for _, pattern := range patterns {
			// 检查 effect 是否匹配
			if containsKeywords(rel.Result, []string{pattern.Effect}) {
				return true, fmt.Sprintf("命中伪因果模式: %s → %s (中介: %s, 原因: %s)",
					pattern.Cause, pattern.Effect, pattern.Mediator, pattern.Reason)
			}
		}
	}

	// 检查 Property (属性/机制) 是否命中模式
	propertyKey := normalizeKey(rel.Property)
	if patterns, exists := sf.patterns[propertyKey]; exists {
		for _, pattern := range patterns {
			if containsKeywords(rel.Result, []string{pattern.Effect}) {
				return true, fmt.Sprintf("命中伪因果模式: %s → %s (原因: %s)",
					pattern.Cause, pattern.Effect, pattern.Reason)
			}
		}
	}

	return false, ""
}

// checkTemporalOrder 检查时序逻辑合理性
func (sf *SpuriousFilter) checkTemporalOrder(rel CausalRelation) (bool, string) {
	// 从证据文本中提取时间信息 (简化实现,实际可以更复杂)
	// 如果存在 Timestamp,检查因果时序
	if !rel.Timestamp.IsZero() {
		// 检查是否有明确的"结果在原因之前"的逻辑错误
		// 这里简化为检查证据文本中的时序关键词
		for _, evidence := range rel.Evidence {
			// 检查是否包含"之前就"、"早已"等时序倒置关键词
			if containsTemporalInversion(evidence, rel.Mediator, rel.Result) {
				return true, "时序逻辑不合理: 结果出现在原因之前"
			}
		}
	}

	return false, ""
}

// isRuleEnabled 检查规则是否启用
func (sf *SpuriousFilter) isRuleEnabled(ruleName string) bool {
	for _, enabled := range sf.enabledRules {
		if enabled == ruleName {
			return true
		}
	}
	return false
}

// EnableRule 启用过滤规则
func (sf *SpuriousFilter) EnableRule(ruleName string) {
	if !sf.isRuleEnabled(ruleName) {
		sf.enabledRules = append(sf.enabledRules, ruleName)
	}
}

// DisableRule 禁用过滤规则
func (sf *SpuriousFilter) DisableRule(ruleName string) {
	filtered := make([]string, 0)
	for _, rule := range sf.enabledRules {
		if rule != ruleName {
			filtered = append(filtered, rule)
		}
	}
	sf.enabledRules = filtered
}

// loadPatternsFromYAML 从YAML文件加载伪因果模式库
func loadPatternsFromYAML(filePath string) ([]SpuriousPattern, error) {
	data, err := os.ReadFile(filePath)
	if err != nil {
		return nil, err
	}

	// 尝试解析为完整的库结构 (包含 version, domain, patterns)
	var library SpuriousPatternLibrary
	if err := yaml.Unmarshal(data, &library); err == nil && len(library.Patterns) > 0 {
		return library.Patterns, nil
	}

	// 如果失败,尝试直接解析为 patterns 数组
	var patterns []SpuriousPattern
	if err := yaml.Unmarshal(data, &patterns); err != nil {
		return nil, fmt.Errorf("无法解析YAML文件为伪因果模式: %w", err)
	}

	return patterns, nil
}

// normalizeKey 规范化关键词 (去除空格,转小写)
func normalizeKey(text string) string {
	return strings.ToLower(strings.TrimSpace(text))
}

// containsKeywords 检查文本是否包含关键词
func containsKeywords(text string, keywords []string) bool {
	textLower := strings.ToLower(text)
	for _, keyword := range keywords {
		if strings.Contains(textLower, strings.ToLower(keyword)) {
			return true
		}
	}
	return false
}

// containsTemporalInversion 检查文本是否包含时序倒置关键词
func containsTemporalInversion(evidence, cause, effect string) bool {
	// 简化实现: 检查"结果在原因之前"的语言模式
	// 例如: "摔倒之前地面就已经湿滑了" (正常)
	//       "地面湿滑之前就已经摔倒了" (倒置)

	inversionPatterns := []string{
		"之前就已经",
		"早已",
		"早就",
	}

	evidenceLower := strings.ToLower(evidence)

	for _, pattern := range inversionPatterns {
		patternIdx := strings.Index(evidenceLower, pattern)
		if patternIdx == -1 {
			continue
		}

		// 检查效果是否出现在模式之前 (时序倒置)
		effectIdx := strings.Index(evidenceLower, strings.ToLower(effect))
		causeIdx := strings.Index(evidenceLower, strings.ToLower(cause))

		if effectIdx != -1 && effectIdx < patternIdx && causeIdx > patternIdx {
			return true // 结果在"之前就"之前,原因在之后 → 倒置
		}
	}

	return false
}

// GetFilterStatistics 获取过滤统计信息
func (sf *SpuriousFilter) GetFilterStatistics() map[string]interface{} {
	return map[string]interface{}{
		"pattern_count":   len(sf.patterns),
		"min_pmi":         sf.minPMI,
		"min_co_occur":    sf.minCoOccur,
		"enabled_rules":   sf.enabledRules,
		"timestamp":       time.Now().Format(time.RFC3339),
	}
}
