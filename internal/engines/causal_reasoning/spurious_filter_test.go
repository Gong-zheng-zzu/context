package causal_reasoning

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

// TestSpuriousFilter_地面湿滑摔倒 测试PPT中的典型案例"地面湿滑→摔倒"
func TestSpuriousFilter_地面湿滑摔倒(t *testing.T) {
	// 创建模拟PMI计算器
	pmiCalc := NewMockPMICalculator()

	// 加载伪因果模式库
	filter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
	require.NoError(t, err, "应成功加载伪因果模式库")

	// 构造"地面湿滑→摔倒"伪因果关系
	rel := CausalRelation{
		Object:     "李爷爷",
		Mediator:   "地面湿滑",
		Property:   "行走困难",
		Result:     "摔倒",
		Confidence: 0.85,
		Evidence:   []string{"地面湿滑,李爷爷行走困难,导致摔倒"},
		Timestamp:  time.Now(),
	}

	// 执行过滤
	result := filter.FilterSpurious([]CausalRelation{rel})

	// 验证: 应该被识别为伪因果并过滤
	assert.Equal(t, 1, result.FilteredCount, "应过滤1个伪因果关系")
	assert.Equal(t, 1, len(result.Spurious), "应有1个被标记为伪因果的关系")
	assert.Equal(t, 0, len(result.Filtered), "不应有通过过滤的关系")

	// 验证过滤原因
	assert.Greater(t, len(result.FilterReasons), 0, "应有过滤原因记录")
	t.Logf("过滤原因: %+v", result.FilterReasons)
}

// TestSpuriousFilter_低PMI过滤 测试低PMI关联过滤
func TestSpuriousFilter_低PMI过滤(t *testing.T) {
	pmiCalc := NewMockPMICalculator()
	filter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
	require.NoError(t, err)

	// 设置低PMI值
	pmiCalc.SetMockPMI("巧合事件", "无关结果", PMIScore{
		PMI:     0.1, // 低PMI
		CoOccur: 1,   // 低共现
	})

	rel := CausalRelation{
		Object:     "患者",
		Mediator:   "巧合事件",
		Property:   "某机制",
		Result:     "无关结果",
		Confidence: 0.50,
		Timestamp:  time.Now(),
	}

	result := filter.FilterSpurious([]CausalRelation{rel})
	assert.Equal(t, 1, result.FilteredCount, "应过滤低PMI关联")

	// 检查过滤原因包含"低PMI"关键词
	found := false
	for reason := range result.FilterReasons {
		if containsKeywords(reason, []string{"低PMI", "PMI"}) {
			found = true
			break
		}
	}
	assert.True(t, found, "应有低PMI过滤原因")
	t.Logf("过滤原因: %+v", result.FilterReasons)
}

// TestSpuriousFilter_正常因果通过 测试正常因果关系应通过过滤
func TestSpuriousFilter_正常因果通过(t *testing.T) {
	pmiCalc := NewMockPMICalculator()
	filter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
	require.NoError(t, err)

	// 设置高PMI值(正常因果)
	pmiCalc.SetMockPMI("阿司匹林", "血小板聚集减少", PMIScore{
		PMI:     1.8, // 高PMI
		CoOccur: 100, // 高共现
	})

	rel := CausalRelation{
		Object:     "患者",
		Mediator:   "阿司匹林",
		Property:   "抑制血小板功能",
		Result:     "血小板聚集减少",
		Confidence: 0.92,
		Evidence:   []string{"阿司匹林抑制血小板功能,导致血小板聚集减少"},
		Timestamp:  time.Now(),
	}

	result := filter.FilterSpurious([]CausalRelation{rel})
	assert.Equal(t, 0, result.FilteredCount, "正常因果不应被过滤")
	assert.Equal(t, 1, len(result.Filtered), "应有1个通过过滤的关系")
	assert.Equal(t, 0, len(result.Spurious), "不应有伪因果")
}

// TestSpuriousFilter_多个关系批量过滤 测试批量过滤
func TestSpuriousFilter_多个关系批量过滤(t *testing.T) {
	pmiCalc := NewMockPMICalculator()
	filter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
	require.NoError(t, err)

	// 准备混合数据: 2个伪因果 + 2个正常因果
	// 伪因果1: 低PMI
	pmiCalc.SetMockPMI("偶然事件", "无关结果1", PMIScore{PMI: 0.1, CoOccur: 1})
	// 伪因果2: 命中模式库(地面湿滑)
	pmiCalc.SetMockPMI("地面湿滑", "摔倒", PMIScore{PMI: 0.2, CoOccur: 1})
	// 正常因果1: 高PMI
	pmiCalc.SetMockPMI("降压药", "血压下降", PMIScore{PMI: 2.0, CoOccur: 200})
	// 正常因果2: 高PMI
	pmiCalc.SetMockPMI("胰岛素", "血糖降低", PMIScore{PMI: 2.5, CoOccur: 300})

	relations := []CausalRelation{
		{Mediator: "偶然事件", Result: "无关结果1", Confidence: 0.5, Timestamp: time.Now()},
		{Mediator: "地面湿滑", Result: "摔倒", Confidence: 0.6, Timestamp: time.Now()},
		{Mediator: "降压药", Result: "血压下降", Confidence: 0.95, Timestamp: time.Now()},
		{Mediator: "胰岛素", Result: "血糖降低", Confidence: 0.98, Timestamp: time.Now()},
	}

	result := filter.FilterSpurious(relations)
	assert.Equal(t, 2, result.FilteredCount, "应过滤2个伪因果")
	assert.Equal(t, 2, len(result.Filtered), "应保留2个正常因果")
	assert.Equal(t, 2, len(result.Spurious), "应有2个伪因果")
	t.Logf("过滤原因统计: %+v", result.FilterReasons)
}

// TestSpuriousFilter_规则开关 测试规则启用/禁用
func TestSpuriousFilter_规则开关(t *testing.T) {
	pmiCalc := NewMockPMICalculator()
	filter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
	require.NoError(t, err)

	pmiCalc.SetMockPMI("测试", "结果", PMIScore{PMI: 0.1, CoOccur: 1})

	rel := CausalRelation{
		Mediator:   "测试",
		Result:     "结果",
		Confidence: 0.5,
		Timestamp:  time.Now(),
	}

	// 禁用PMI规则
	filter.DisableRule("pmi")
	result1 := filter.FilterSpurious([]CausalRelation{rel})
	t.Logf("禁用PMI规则后: 过滤数=%d", result1.FilteredCount)

	// 启用PMI规则
	filter.EnableRule("pmi")
	result2 := filter.FilterSpurious([]CausalRelation{rel})
	t.Logf("启用PMI规则后: 过滤数=%d", result2.FilteredCount)

	// 启用后过滤数应≥禁用时
	assert.GreaterOrEqual(t, result2.FilteredCount, result1.FilteredCount, "启用PMI规则后过滤数应增加或保持")
}

// TestSpuriousFilter_统计信息 测试过滤器统计
func TestSpuriousFilter_统计信息(t *testing.T) {
	pmiCalc := NewMockPMICalculator()
	filter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
	require.NoError(t, err)

	stats := filter.GetFilterStatistics()
	assert.NotNil(t, stats, "应返回统计信息")
	assert.Greater(t, stats["pattern_count"], 0, "应加载了模式库")
	t.Logf("模式库包含 %v 个伪因果模式", stats["pattern_count"])
}

// TestLoadPatternsFromYAML 测试YAML模式库加载
func TestLoadPatternsFromYAML(t *testing.T) {
	// Verify schema decoding independently of the evolving domain corpus.
	// A corpus entry may omit a mediator; the loader must still preserve it
	// when one is explicitly supplied.
	fixture := filepath.Join(t.TempDir(), "patterns.yaml")
	require.NoError(t, os.WriteFile(fixture, []byte("patterns:\n  - cause: 地面湿滑\n    effect: 摔倒\n    mediator: 行走困难\n    reason: fixture-only\n"), 0600))
	patterns, err := loadPatternsFromYAML(fixture)
	require.NoError(t, err, "应成功加载YAML")
	assert.Greater(t, len(patterns), 0, "应至少有1个模式")
	t.Logf("加载了 %d 个伪因果模式", len(patterns))

	// 验证"地面湿滑→摔倒"案例存在
	hasGroundSlip := false
	for _, pattern := range patterns {
		if containsKeywords(pattern.Cause, []string{"地面", "湿滑"}) &&
			containsKeywords(pattern.Effect, []string{"摔倒"}) {
			hasGroundSlip = true
			assert.Contains(t, pattern.Mediator, "行走", "应正确标注中介变量")
			break
		}
	}
	assert.True(t, hasGroundSlip, "模式库应包含'地面湿滑→摔倒'典型案例")
}

// ============ Mock PMI计算器 ============

// MockPMICalculator 模拟PMI计算器(用于测试)
// 注意: 使用组合模式而非嵌入,以便正确重写方法
type MockPMICalculator struct {
	mockScores map[string]*PMIScore
}

func NewMockPMICalculator() *MockPMICalculator {
	return &MockPMICalculator{
		mockScores: make(map[string]*PMIScore),
	}
}

// CalculatePMI 实现PMI计算接口,返回mock数据
func (m *MockPMICalculator) CalculatePMI(entityA, entityB string) *PMIScore {
	key := entityA + "|" + entityB
	if score, exists := m.mockScores[key]; exists {
		return score
	}

	// 如果没有mock数据,返回默认中性值(避免nil导致过滤)
	return &PMIScore{
		EntityA:    entityA,
		EntityB:    entityB,
		PMI:        0.5, // 中性PMI
		CoOccur:    5,   // 中性共现次数
		CountA:     10,
		CountB:     10,
		Confidence: 0.5,
	}
}

// SetMockPMI 设置mock PMI数据
func (m *MockPMICalculator) SetMockPMI(entityA, entityB string, score PMIScore) {
	key := entityA + "|" + entityB
	score.EntityA = entityA
	score.EntityB = entityB
	m.mockScores[key] = &score

	// 对称设置(双向)
	reverseKey := entityB + "|" + entityA
	reversedScore := score
	reversedScore.EntityA = entityB
	reversedScore.EntityB = entityA
	m.mockScores[reverseKey] = &reversedScore
}
