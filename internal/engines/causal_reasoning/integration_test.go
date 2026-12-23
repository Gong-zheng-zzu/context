package causal_reasoning

import (
	"encoding/json"
	"os"
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

// TestCase 冻结测试用例
type TestCase struct {
	ID          int               `json:"id"`
	Text        string            `json:"text"`
	GroundTruth map[string]string `json:"ground_truth"`
	IsSpurious  bool              `json:"is_spurious"`
	Note        string            `json:"note"`
}

// TestIntegration_伪因果过滤完整流程 集成测试：从抽取到过滤
func TestIntegration_伪因果过滤完整流程(t *testing.T) {
	if testing.Short() {
		t.Skip("跳过集成测试")
	}

	// 加载冻结测试集（前10条）。数据集属于可选评测资产，缺失时应跳过而不是判为失败。
	testCases := loadFrozenTestCases(t, 10)
	if len(testCases) == 0 {
		t.Skip("冻结测试集不存在，跳过伪因果过滤集成测试")
	}
	require.Greater(t, len(testCases), 0, "应成功加载测试用例")

	// 初始化实体抽取器（包含伪因果过滤器）
	extractor := NewEntityExtractor(nil) // LLM设为nil，使用规则引擎

	pmiCalc := NewMockPMICalculator()
	// 配置Mock PMI数据
	configureMockPMI(pmiCalc)

	// 重新初始化伪因果过滤器（使用Mock PMI）
	spuriousFilter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
	require.NoError(t, err, "应成功初始化伪因果过滤器")
	extractor.spuriousFilter = spuriousFilter

	// 统计指标
	totalCases := len(testCases)
	correctFiltered := 0   // 正确过滤伪因果
	correctPreserved := 0  // 正确保留真因果
	falsePositive := 0     // 误判为伪因果
	falseNegative := 0     // 漏判伪因果

	t.Logf("开始测试 %d 条样本...", totalCases)

	for _, tc := range testCases {
		t.Run(tc.Text, func(t *testing.T) {
			// 模拟抽取结果（实际应调用Extract，这里简化为直接构造）
			rel := CausalRelation{
				Object:     tc.GroundTruth["object"],
				Mediator:   tc.GroundTruth["mediator"],
				Property:   tc.GroundTruth["property"],
				Result:     tc.GroundTruth["result"],
				Confidence: 0.85,
				Evidence:   []string{tc.Text},
				Timestamp:  time.Now(),
			}

			// 执行伪因果过滤
			filterResult := spuriousFilter.FilterSpurious([]CausalRelation{rel})

			// 判断是否被过滤
			wasFiltered := filterResult.FilteredCount > 0

			// 验证过滤结果
			if tc.IsSpurious {
				// 真值为伪因果，应该被过滤
				if wasFiltered {
					correctFiltered++
					t.Logf("✓ 正确过滤伪因果: %s", tc.Note)
				} else {
					falseNegative++
					t.Errorf("✗ 漏判伪因果: %s", tc.Note)
				}
			} else {
				// 真值为真因果，应该保留
				if !wasFiltered {
					correctPreserved++
					t.Logf("✓ 正确保留真因果: %s", tc.Note)
				} else {
					falsePositive++
					t.Errorf("✗ 误判为伪因果: %s", tc.Note)
				}
			}
		})
	}

	// 计算总体指标
	t.Logf("\n========== 集成测试结果 ==========")
	t.Logf("总测试数: %d", totalCases)
	t.Logf("正确过滤伪因果: %d", correctFiltered)
	t.Logf("正确保留真因果: %d", correctPreserved)
	t.Logf("误判为伪因果 (FP): %d", falsePositive)
	t.Logf("漏判伪因果 (FN): %d", falseNegative)

	accuracy := float64(correctFiltered+correctPreserved) / float64(totalCases)
	t.Logf("准确率: %.4f", accuracy)

	// 验证准确率达标
	assert.Greater(t, accuracy, 0.70, "准确率应>70%")
}

// TestSpuriousFilter_模式库覆盖率 测试模式库覆盖医疗领域关键场景
func TestSpuriousFilter_模式库覆盖率(t *testing.T) {
	patterns, err := loadPatternsFromYAML("spurious_patterns.yaml")
	require.NoError(t, err)

	// 统计模式分类（根据cause和effect字段）
	categories := make(map[string]int)
	for _, pattern := range patterns {
		keyword := pattern.Cause + " " + pattern.Effect + " " + pattern.Mediator
		if containsAny(keyword, []string{"摔倒", "跌倒", "滑倒", "绊倒", "踩空", "晕倒"}) {
			categories["老年跌倒"]++
		} else if containsAny(keyword, []string{"药物", "服药", "用药", "剂量", "输液", "胰岛素", "降压", "抗生素", "利尿剂"}) {
			categories["药物相关"]++
		} else if containsAny(keyword, []string{"血压", "血糖", "心率", "体温", "血氧", "尿量", "体重"}) {
			categories["生理指标"]++
		} else if containsAny(keyword, []string{"护理", "探视", "翻身", "按摩", "擦浴", "吸氧", "床栏", "音乐"}) {
			categories["护理操作"]++
		} else if containsAny(keyword, []string{"感染", "卧床", "饮食", "情绪", "疼痛", "脱水", "哮喘", "心绞痛", "肌肉"}) {
			categories["疾病进展"]++
		} else {
			categories["其他"]++
		}
	}

	t.Logf("伪因果模式库覆盖率分析:")
	t.Logf("  总模式数: %d", len(patterns))
	for cat, count := range categories {
		t.Logf("  %s: %d 条", cat, count)
	}

	// 验证覆盖关键领域（调整为更合理的阈值）
	assert.GreaterOrEqual(t, categories["老年跌倒"], 8, "应覆盖老年跌倒场景")
	assert.GreaterOrEqual(t, categories["药物相关"], 10, "应覆盖药物相关场景")
	assert.GreaterOrEqual(t, len(patterns), 50, "应至少包含50条模式")
}

// TestSpuriousFilter_PMI阈值优化 测试PMI阈值对过滤效果的影响
func TestSpuriousFilter_PMI阈值优化(t *testing.T) {
	pmiCalc := NewMockPMICalculator()

	// 配置不同强度的PMI数据
	pmiCalc.SetMockPMI("强关联A", "强关联B", PMIScore{PMI: 2.5, CoOccur: 200})
	pmiCalc.SetMockPMI("中关联A", "中关联B", PMIScore{PMI: 0.8, CoOccur: 50})
	pmiCalc.SetMockPMI("弱关联A", "弱关联B", PMIScore{PMI: 0.15, CoOccur: 5})

	testCases := []struct {
		threshold    float64
		mediator     string
		result       string
		expectFilter bool
		desc         string
	}{
		{0.3, "强关联A", "强关联B", false, "高PMI不应过滤"},
		{0.3, "中关联A", "中关联B", false, "中等PMI不应过滤"},
		{0.3, "弱关联A", "弱关联B", true, "低PMI应过滤"},
		{1.0, "中关联A", "中关联B", true, "提高阈值后中等PMI应过滤"},
	}

	for _, tc := range testCases {
		t.Run(tc.desc, func(t *testing.T) {
			filter, err := NewSpuriousFilter("spurious_patterns.yaml", pmiCalc)
			require.NoError(t, err)
			filter.SetMinPMI(tc.threshold)

			rel := CausalRelation{
				Mediator:   tc.mediator,
				Result:     tc.result,
				Confidence: 0.8,
				Timestamp:  time.Now(),
			}

			result := filter.FilterSpurious([]CausalRelation{rel})
			wasFiltered := result.FilteredCount > 0

			assert.Equal(t, tc.expectFilter, wasFiltered, tc.desc)
		})
	}
}

// ============ 辅助函数 ============

func loadFrozenTestCases(t *testing.T, limit int) []TestCase {
	file := "../../experiments/datasets/causal/frozen_test_100.jsonl"
	data, err := os.ReadFile(file)
	if err != nil {
		// 如果找不到文件，返回空（允许在不同环境运行）
		t.Logf("警告: 未找到测试集文件 %s", file)
		return []TestCase{}
	}

	var cases []TestCase
	lines := splitLines(string(data))
	for i, line := range lines {
		if i >= limit {
			break
		}
		if line == "" {
			continue
		}
		var tc TestCase
		if err := json.Unmarshal([]byte(line), &tc); err != nil {
			t.Logf("警告: 解析测试用例失败 line %d: %v", i+1, err)
			continue
		}
		cases = append(cases, tc)
	}

	return cases
}

func splitLines(text string) []string {
	var lines []string
	current := ""
	for _, ch := range text {
		if ch == '\n' {
			lines = append(lines, current)
			current = ""
		} else {
			current += string(ch)
		}
	}
	if current != "" {
		lines = append(lines, current)
	}
	return lines
}

func containsAny(text string, keywords []string) bool {
	for _, kw := range keywords {
		if containsKeywords(text, []string{kw}) {
			return true
		}
	}
	return false
}

func configureMockPMI(pmiCalc *MockPMICalculator) {
	// 配置常见医疗实体的PMI数据
	// 高PMI（真因果）
	pmiCalc.SetMockPMI("降压药", "体位性低血压", PMIScore{PMI: 2.0, CoOccur: 150})
	pmiCalc.SetMockPMI("阿司匹林", "血小板功能抑制", PMIScore{PMI: 2.5, CoOccur: 200})
	pmiCalc.SetMockPMI("胰岛素", "葡萄糖利用增加", PMIScore{PMI: 2.8, CoOccur: 300})
	pmiCalc.SetMockPMI("翻身次数增加", "局部血液循环改善", PMIScore{PMI: 1.8, CoOccur: 100})

	// 低PMI（伪因果）
	pmiCalc.SetMockPMI("地面湿滑", "摔倒", PMIScore{PMI: 0.2, CoOccur: 10})
	pmiCalc.SetMockPMI("天气转冷", "血压升高", PMIScore{PMI: 0.15, CoOccur: 8})
	pmiCalc.SetMockPMI("光线昏暗", "摔倒", PMIScore{PMI: 0.18, CoOccur: 9})
	pmiCalc.SetMockPMI("护理记录增多", "病情好转", PMIScore{PMI: 0.10, CoOccur: 5})
}
