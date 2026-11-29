package security

import (
	"context"
	"fmt"
	"log"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

// MultiLayerDetector 多层检测器
type MultiLayerDetector struct {
	// 各层检测器
	regexDetector *Detector          // Layer 1: 正则
	dictMatcher   *DictionaryMatcher // Layer 2: 词典
	contextEngine *ContextRuleEngine // Layer 4: 上下文规则
	llmDetector   *LLMDetector       // Layer 5: LLM

	// 🆕 理论创新模型
	pccmModel      *ProgressiveConfidenceModel         // PCCM渐进式置信度累积模型
	casiaAlgorithm *ContextAwareSensitiveInfoAlgorithm // CASIA上下文感知算法

	// 配置
	weights        map[int]float64 // 各层权重
	threshold      float64         // 置信度阈值
	earlyStop      bool            // 是否提前终止
	parallelLayers []int           // 可并行执行的层
	usePCCM        bool            // 🆕 是否使用PCCM模型
	useCASIA       bool            // 🆕 是否使用CASIA算法
	pccmConfig     PCCMSecurityConfig

	// 统计
	stats *DetectionStats
	mu    sync.RWMutex
}

const PCCMSecurityConfigVersion = "pccm-s-fixed-v1"

// PCCMSecurityConfig is the frozen, hand-configured PCCM-S fusion contract.
// CalibrationSource is explicit so fixed weights are never presented as a
// learned or validated calibration artifact.
type PCCMSecurityConfig struct {
	Version                  string          `json:"version"`
	CalibrationSource        string          `json:"calibration_source"`
	LayerWeights             map[int]float64 `json:"layer_weights"`
	EnhancementPerExtraLayer float64         `json:"enhancement_per_extra_layer"`
	DecisionThreshold        float64         `json:"decision_threshold"`
	// LayerActivationThreshold 是层数计入协同增强因子的置信度下限，
	// 与既有生产行为（>0.3 计为有效层）保持一致。
	LayerActivationThreshold float64 `json:"layer_activation_threshold"`
}

func DefaultPCCMSecurityConfig() PCCMSecurityConfig {
	return PCCMSecurityConfig{
		Version:                  PCCMSecurityConfigVersion,
		CalibrationSource:        "fixed_unvalidated",
		LayerWeights:             map[int]float64{1: 0.70, 2: 0.10, 4: 0.15, 5: 0.05},
		EnhancementPerExtraLayer: 0.05,
		DecisionThreshold:        0.45,
		LayerActivationThreshold: 0.3,
	}
}

// DetectionStats 检测统计
type DetectionStats struct {
	TotalDetections int64
	LayerUsage      map[int]int64
	AverageLatency  time.Duration
	EarlyStopCount  int64
	ConflictCount   int64
}

// LayerResult 单层检测结果
type LayerResult struct {
	LayerID     int
	Items       []SensitiveInfo
	Confidence  float64
	ProcessTime time.Duration
	Error       error
}

// FusionResult 融合结果
type FusionResult struct {
	FinalItems        []SensitiveInfo
	FinalConfidence   float64
	LayersUsed        []int
	ConflictsResolved int
	TotalTime         time.Duration
	Details           map[int]*LayerResult
}

// MultiLayerConfiguration is emitted with a scan result so an experiment can
// prove which detection path actually produced its outcome.
type MultiLayerConfiguration struct {
	PCCMEnabled  bool               `json:"pccm_enabled"`
	CASIAEnabled bool               `json:"casia_enabled"`
	EarlyStop    bool               `json:"early_stop"`
	PCCM         PCCMSecurityConfig `json:"pccm_s"`
	CASIA        CASIAConfig        `json:"casia"`
}

// NewMultiLayerDetector 创建多层检测器
func NewMultiLayerDetector(ollamaURL, llmModel string) *MultiLayerDetector {
	// PCCM-S 配置唯一来源：显式校准产物 > 环境变量覆盖 > 默认值。
	// 模型与配置快照必须共享同一份配置，否则审计上报的权重会与实际计算不一致。
	pccmConfig := resolvePCCMConfig()

	return &MultiLayerDetector{
		regexDetector: NewDetector(),
		dictMatcher:   NewDictionaryMatcher(),
		contextEngine: NewContextRuleEngine(),
		llmDetector:   NewLLMDetector(ollamaURL, llmModel, 30*time.Second),

		// 🆕 初始化理论创新模型（PCCM-S 单一真源）
		pccmModel:      NewProgressiveConfidenceModelWithConfig(pccmConfig),
		casiaAlgorithm: NewContextAwareSensitiveInfoAlgorithm(),

		weights: map[int]float64{
			1: 0.10, // 正则
			2: 0.15, // 词典
			4: 0.15, // 上下文
			5: 0.40, // LLM
		},
		threshold:      0.45, // 平衡精确率和召回率的最优阈值
		earlyStop:      true,
		parallelLayers: []int{1, 2, 4}, // L1, L2, L4可并行
		usePCCM:        true,           // 🆕 默认启用PCCM
		useCASIA:       true,           // 🆕 默认启用CASIA
		pccmConfig:     pccmConfig,
		stats: &DetectionStats{
			LayerUsage: make(map[int]int64),
		},
	}
}

// pccmCalibrationArtifactEnv 指定显式校准产物路径。
//
// 未设置时，配置来源与环境变量/默认值完全一致，检测结果不受影响。
const pccmCalibrationArtifactEnv = "PCCM_CALIBRATION_ARTIFACT"

// PCCMCalibrationProvider 由 calibration 包在 init 阶段注册，用于按路径加载校准产物。
//
// 设计约束：internal/security/calibration 依赖 internal/security（使用
// PCCMSecurityConfig），因此 security 不能反向 import calibration。这里只暴露一个
// 注册钩子，实现由 calibration 包注入。
type PCCMCalibrationProvider func(path string) (PCCMSecurityConfig, error)

var (
	pccmCalibrationProviderMu sync.RWMutex
	pccmCalibrationProvider   PCCMCalibrationProvider
)

// RegisterPCCMCalibrationProvider 注册校准产物加载实现（由 calibration 包调用）。
// 重复注册以最后一次为准；传入 nil 表示注销。
func RegisterPCCMCalibrationProvider(provider PCCMCalibrationProvider) {
	pccmCalibrationProviderMu.Lock()
	defer pccmCalibrationProviderMu.Unlock()
	pccmCalibrationProvider = provider
}

// resolvePCCMConfig 按「显式校准产物 → 环境变量 → 默认值」的顺序解析 PCCM-S 配置。
//
// 任何一步失败都记录日志并继续回退，保证服务不会因为配置缺失或产物损坏而启动失败。
func resolvePCCMConfig() PCCMSecurityConfig {
	config := PCCMSecurityConfigFromEnv()

	artifactPath := strings.TrimSpace(os.Getenv(pccmCalibrationArtifactEnv))
	if artifactPath == "" {
		return config
	}

	pccmCalibrationProviderMu.RLock()
	provider := pccmCalibrationProvider
	pccmCalibrationProviderMu.RUnlock()

	if provider == nil {
		log.Printf("⚠️ [PCCM校准] 已设置 %s 但未注册校准加载实现，回退到环境变量/默认权重", pccmCalibrationArtifactEnv)
		return config
	}

	fromArtifact, err := provider(artifactPath)
	if err != nil {
		log.Printf("⚠️ [PCCM校准] 校准产物加载失败，回退到环境变量/默认权重: path=%s, err=%v", artifactPath, err)
		return config
	}

	log.Printf("✅ [PCCM校准] 已加载校准产物: path=%s, source=%s, version=%s",
		artifactPath, fromArtifact.CalibrationSource, fromArtifact.Version)
	return fromArtifact
}

// Detect 多层检测
func (mld *MultiLayerDetector) Detect(ctx context.Context, text string) (*FusionResult, error) {
	startTime := time.Now()

	result := &FusionResult{
		FinalItems: make([]SensitiveInfo, 0),
		LayersUsed: make([]int, 0),
		Details:    make(map[int]*LayerResult),
	}

	// Layer 1: 正则检测（必须执行）
	layer1Result := mld.executeLayer1(text)
	result.Details[1] = layer1Result
	result.LayersUsed = append(result.LayersUsed, 1)

	// 检查是否可以提前终止
	if mld.earlyStop && layer1Result.Confidence >= mld.threshold {
		result.FinalItems = layer1Result.Items
		result.FinalConfidence = layer1Result.Confidence
		result.TotalTime = time.Since(startTime)
		mld.updateStats(result)
		return result, nil
	}

	// Layer 2: 词典匹配（快速）
	layer2Result := mld.executeLayer2(text)
	result.Details[2] = layer2Result
	result.LayersUsed = append(result.LayersUsed, 2)

	// 融合L1和L2
	merged12 := mld.mergeResults([]LayerResult{*layer1Result, *layer2Result})
	confidence12 := mld.calculateConfidence([]LayerResult{*layer1Result, *layer2Result})

	if mld.earlyStop && confidence12 >= mld.threshold {
		result.FinalItems = merged12
		result.FinalConfidence = confidence12
		result.TotalTime = time.Since(startTime)
		mld.updateStats(result)
		return result, nil
	}

	// Layer 4: 上下文规则（NER结果为空，暂时传空）
	layer4Result := mld.executeLayer4(text, []NERResult{})
	result.Details[4] = layer4Result
	result.LayersUsed = append(result.LayersUsed, 4)

	// 融合L1, L2, L4
	merged124 := mld.mergeResults([]LayerResult{*layer1Result, *layer2Result, *layer4Result})
	confidence124 := mld.calculateConfidence([]LayerResult{*layer1Result, *layer2Result, *layer4Result})

	if mld.earlyStop && confidence124 >= mld.threshold {
		result.FinalItems = merged124
		result.FinalConfidence = confidence124
		result.TotalTime = time.Since(startTime)
		mld.updateStats(result)
		return result, nil
	}

	// Layer 5: LLM检测（最慢，按需调用）
	// 提取已标记的范围
	markedRanges := mld.extractMarkedRanges(merged124)
	layer5Result := mld.executeLayer5(ctx, text, markedRanges)
	result.Details[5] = layer5Result
	result.LayersUsed = append(result.LayersUsed, 5)

	// 最终融合
	allResults := []LayerResult{*layer1Result, *layer2Result, *layer4Result, *layer5Result}
	result.FinalItems = mld.mergeResults(allResults)
	result.FinalConfidence = mld.calculateConfidence(allResults)
	result.ConflictsResolved = mld.countConflicts(allResults)
	result.TotalTime = time.Since(startTime)

	mld.updateStats(result)

	return result, nil
}

// executeLayer1 执行Layer 1（正则检测）
func (mld *MultiLayerDetector) executeLayer1(text string) *LayerResult {
	start := time.Now()

	items := mld.regexDetector.Detect(text)

	// 🆕 如果启用CASIA算法，对正则检测结果进行上下文感知调整
	if mld.useCASIA && mld.casiaAlgorithm != nil {
		items = mld.applyCASIA(text, items, true)
	}

	return &LayerResult{
		LayerID:     1,
		Items:       items,
		Confidence:  mld.calculateLayerConfidence(items, 1),
		ProcessTime: time.Since(start),
	}
}

// executeLayer2 执行Layer 2（词典匹配）
func (mld *MultiLayerDetector) executeLayer2(text string) *LayerResult {
	start := time.Now()

	items := mld.dictMatcher.Match(text)

	// 词典层不接 CASIA：它的命中是「身份证」「银行卡」这类明确术语，
	// 不存在形状歧义（号码与工号/订单号难分才是 CASIA 要解决的问题）。
	// 实测 34,145 条判定中，词典层的 CASIA 未改变任何一例结论，
	// 却要多跑一次上下文分析。职责收敛为：CASIA 只服务 L1 号码类与 L4 推断层。

	return &LayerResult{
		LayerID:     2,
		Items:       items,
		Confidence:  mld.calculateLayerConfidence(items, 2),
		ProcessTime: time.Since(start),
	}
}

// executeLayer4 执行Layer 4（上下文规则）
func (mld *MultiLayerDetector) executeLayer4(text string, nerResults []NERResult) *LayerResult {
	start := time.Now()

	matches := mld.contextEngine.Analyze(text, nerResults)

	// 转换为SensitiveInfo
	items := make([]SensitiveInfo, len(matches))
	for i, match := range matches {
		items[i] = match.SensitiveInfo
	}

	// 🆕 如果启用CASIA算法，对每个检测结果进行上下文感知调整。
	// 上下文规则层是推断型：必须传 false，让 CASIA 继续抑制弱匹配，
	// 否则"邮政编码 110101"会被当成密码而产生误报。
	if mld.useCASIA && mld.casiaAlgorithm != nil {
		items = mld.applyCASIA(text, items, false)
	}

	return &LayerResult{
		LayerID:     4,
		Items:       items,
		Confidence:  mld.calculateLayerConfidence(items, 4),
		ProcessTime: time.Since(start),
	}
}

// 🆕 applyCASIA 应用CASIA算法调整置信度
//
// confirmed 表示这批候选项来自"确证型"检测层（正则 L1 / 词典 L2），其命中
// 本身就是可靠证据：上下文里恰好没有该类型关键词时，不应因此被压到过滤阈值
// 之下（这正是 Base64 / 特殊字符混淆样本暴露的缺陷）。
//
// 推断型层（上下文规则 L4）必须传 false：那里的匹配只是弱推断，必须继续接受
// CASIA 的抑制，否则会把"邮政编码 110101"这类正常文本误判为敏感。
func (mld *MultiLayerDetector) applyCASIA(text string, items []SensitiveInfo, confirmed bool) []SensitiveInfo {
	adjustedItems := make([]SensitiveInfo, 0, len(items))

	for _, item := range items {
		// 使用CASIA算法分析上下文
		evidence := mld.casiaAlgorithm.AnalyzeContext(
			text,
			item.Start,
			item.End,
			string(item.Type),
			mld.casiaAlgorithm.config.ContextWindow,
		)
		evidence.BaseConfidence = item.Confidence
		adjustedConf := item.Confidence * evidence.NormalizedWeight
		// 保底：上下文里没有该类型的任何关键词时 NormalizedWeight = 0.5，
		// 直接相乘会把已被正则/词典确证的匹配压到过滤阈值以下而误杀真阳性。
		// 保底只限制"上下文缺失导致的衰减幅度"：仅当上下文不存在净负向证据
		// （RawWeight >= 0，即没有命中负向关键词）时生效。一旦命中负向关键词，
		// 该抑制是有意的、可解释的，不应被保底抵消——否则"工号 13812345678"
		// 这类正则确证的形状误报永远无法被压到过滤阈值以下。推断型层
		// （context）不享受保底。
		if confirmed && evidence.RawWeight >= 0 {
			if floor := item.Confidence * casiaConfidenceFloor(mld.casiaAlgorithm.config); adjustedConf < floor {
				adjustedConf = floor
			}
		}
		evidence.AdjustedScore = adjustedConf

		// 更新置信度
		item.Confidence = adjustedConf
		item.CASIA = &evidence

		// 只保留置信度足够高的结果（过滤掉被CASIA判定为误报的）。
		// 推断型层（context）没有形状证据，靠关键词邻近推断，误报集中在
		// "password/密码"这类语义词上（英文良性集实测 38 条）。其阈值单独可调，
		// 默认与确证层一致，可经 PII_INFERRED_MIN_CONFIDENCE 收紧。
		if adjustedConf > minKeptConfidence(confirmed) {
			adjustedItems = append(adjustedItems, item)
		}
	}

	return adjustedItems
}

const defaultKeptConfidence = 0.3

var (
	inferredThresholdOnce sync.Once
	inferredThreshold     float64
)

// minKeptConfidence 返回某一层保留匹配所需的最低置信度。
// 确证层（regex/dictionary）固定 0.3；推断层（context）可用
// PII_INFERRED_MIN_CONFIDENCE 收紧，用于在保持召回的前提下压低语义词误报。
func minKeptConfidence(confirmed bool) float64 {
	if confirmed {
		return defaultKeptConfidence
	}
	inferredThresholdOnce.Do(func() {
		inferredThreshold = defaultKeptConfidence
		raw := strings.TrimSpace(os.Getenv("PII_INFERRED_MIN_CONFIDENCE"))
		if raw == "" {
			return
		}
		value, err := strconv.ParseFloat(raw, 64)
		if err != nil || value < 0 || value >= 1 {
			log.Printf("[安全检测] 忽略非法的 PII_INFERRED_MIN_CONFIDENCE=%q", raw)
			return
		}
		inferredThreshold = value
	})
	return inferredThreshold
}

// executeLayer5 执行Layer 5（LLM检测）
func (mld *MultiLayerDetector) executeLayer5(ctx context.Context, text string, markedRanges [][2]int) *LayerResult {
	start := time.Now()

	llmResult, err := mld.llmDetector.Detect(ctx, text, markedRanges)
	if err != nil {
		return &LayerResult{
			LayerID:     5,
			Items:       []SensitiveInfo{},
			Confidence:  0,
			ProcessTime: time.Since(start),
			Error:       err,
		}
	}

	// 转换为SensitiveInfo。LLM 返回的 start/end 是字符索引且可能越界，必须钳制到
	// 文本长度内，否则 text[start:end] 会 panic；位置字段不参与判定，仅用于审计。
	items := make([]SensitiveInfo, len(llmResult.Items))
	for i, item := range llmResult.Items {
		start, end := item.Start, item.End
		if start < 0 {
			start = 0
		}
		if start > len(text) {
			start = len(text)
		}
		if end < start {
			end = start
		}
		if end > len(text) {
			end = len(text)
		}
		items[i] = SensitiveInfo{
			Type:       SensitiveType(item.Type),
			Value:      text[start:end],
			Start:      start,
			End:        end,
			Label:      item.Type,
			Position:   start,
			Length:     end - start,
			Confidence: item.Confidence,
			Encrypted:  false,
		}
	}

	return &LayerResult{
		LayerID:     5,
		Items:       items,
		Confidence:  mld.calculateLayerConfidence(items, 5),
		ProcessTime: time.Since(start),
	}
}

// mergeResults 合并多层结果
func (mld *MultiLayerDetector) mergeResults(results []LayerResult) []SensitiveInfo {
	// 使用map去重（基于位置）
	itemMap := make(map[string]SensitiveInfo)

	for _, result := range results {
		for _, item := range result.Items {
			key := fmt.Sprintf("%d-%d", item.Start, item.End)

			// 如果已存在，选择置信度更高的
			if existing, ok := itemMap[key]; ok {
				if item.Confidence > existing.Confidence {
					itemMap[key] = item
				}
			} else {
				itemMap[key] = item
			}
		}
	}

	// 转换为切片
	merged := make([]SensitiveInfo, 0, len(itemMap))
	for _, item := range itemMap {
		merged = append(merged, item)
	}

	return merged
}

// calculateConfidence 计算综合置信度
func (mld *MultiLayerDetector) calculateConfidence(results []LayerResult) float64 {
	if len(results) == 0 {
		return 0
	}

	// 🆕 如果启用PCCM模型，使用PCCM计算置信度
	if mld.usePCCM && mld.pccmModel != nil {
		return mld.calculateConfidenceWithPCCM(results)
	}

	// 原有的简单加权计算（作为后备方案）
	totalWeight := 0.0
	weightedSum := 0.0

	for _, result := range results {
		weight := mld.weights[result.LayerID]
		totalWeight += weight
		weightedSum += weight * result.Confidence
	}

	if totalWeight == 0 {
		return 0
	}

	baseConfidence := weightedSum / totalWeight

	// 一致性加成
	consistencyBonus := mld.calculateConsistencyBonus(results)

	finalConfidence := baseConfidence + consistencyBonus

	// 限制在0-1之间
	if finalConfidence > 1.0 {
		finalConfidence = 1.0
	}

	return finalConfidence
}

// calculateConfidenceWithPCCM 使用PCCM模型计算置信度。
// 置信度融合公式的唯一实现位于 ProgressiveConfidenceModel.CalculateFinalConfidence，
// 此处仅做委托：把实际执行层的置信度组装为 map 交给模型。
func (mld *MultiLayerDetector) calculateConfidenceWithPCCM(results []LayerResult) float64 {
	layerConfidences := make(map[int]float64, len(results))
	for _, result := range results {
		layerConfidences[result.LayerID] = result.Confidence
	}
	return mld.pccmModel.CalculateFinalConfidence(layerConfidences)
}

// calculateLayerConfidence 计算单层置信度
func (mld *MultiLayerDetector) calculateLayerConfidence(items []SensitiveInfo, layerID int) float64 {
	if len(items) == 0 {
		return 0
	}

	// 计算平均置信度
	sum := 0.0
	for _, item := range items {
		sum += item.Confidence
	}

	return sum / float64(len(items))
}

// calculateConsistencyBonus 计算一致性加成
func (mld *MultiLayerDetector) calculateConsistencyBonus(results []LayerResult) float64 {
	// 统计有检测结果的层数
	layersWithResults := 0
	for _, result := range results {
		if len(result.Items) > 0 {
			layersWithResults++
		}
	}

	// 一致性因子 = 0.1 × (一致层数 - 1)
	if layersWithResults > 1 {
		return 0.1 * float64(layersWithResults-1)
	}

	return 0
}

// countConflicts 统计冲突数量
func (mld *MultiLayerDetector) countConflicts(results []LayerResult) int {
	conflicts := 0

	// 简单统计：同一位置有不同类型的检测结果
	positionTypes := make(map[string]map[SensitiveType]bool)

	for _, result := range results {
		for _, item := range result.Items {
			key := fmt.Sprintf("%d-%d", item.Start, item.End)
			if positionTypes[key] == nil {
				positionTypes[key] = make(map[SensitiveType]bool)
			}
			positionTypes[key][item.Type] = true
		}
	}

	for _, types := range positionTypes {
		if len(types) > 1 {
			conflicts++
		}
	}

	return conflicts
}

// extractMarkedRanges 提取已标记的范围
func (mld *MultiLayerDetector) extractMarkedRanges(items []SensitiveInfo) [][2]int {
	ranges := make([][2]int, len(items))
	for i, item := range items {
		ranges[i] = [2]int{item.Start, item.End}
	}
	return ranges
}

// updateStats 更新统计信息
func (mld *MultiLayerDetector) updateStats(result *FusionResult) {
	mld.mu.Lock()
	defer mld.mu.Unlock()

	mld.stats.TotalDetections++

	for _, layerID := range result.LayersUsed {
		mld.stats.LayerUsage[layerID]++
	}

	// 更新平均延迟
	if mld.stats.TotalDetections == 1 {
		mld.stats.AverageLatency = result.TotalTime
	} else {
		mld.stats.AverageLatency = (mld.stats.AverageLatency*time.Duration(mld.stats.TotalDetections-1) + result.TotalTime) / time.Duration(mld.stats.TotalDetections)
	}

	if len(result.LayersUsed) < 5 {
		mld.stats.EarlyStopCount++
	}

	if result.ConflictsResolved > 0 {
		mld.stats.ConflictCount++
	}
}

// GetStats 获取统计信息
func (mld *MultiLayerDetector) GetStats() *DetectionStats {
	mld.mu.RLock()
	defer mld.mu.RUnlock()

	// 返回副本
	statsCopy := &DetectionStats{
		TotalDetections: mld.stats.TotalDetections,
		LayerUsage:      make(map[int]int64),
		AverageLatency:  mld.stats.AverageLatency,
		EarlyStopCount:  mld.stats.EarlyStopCount,
		ConflictCount:   mld.stats.ConflictCount,
	}

	for k, v := range mld.stats.LayerUsage {
		statsCopy.LayerUsage[k] = v
	}

	return statsCopy
}

// SetThreshold 设置置信度阈值
func (mld *MultiLayerDetector) SetThreshold(threshold float64) {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	mld.threshold = threshold
}

// EnableEarlyStop 启用提前终止
func (mld *MultiLayerDetector) EnableEarlyStop() {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	mld.earlyStop = true
}

// DisableEarlyStop 禁用提前终止
func (mld *MultiLayerDetector) DisableEarlyStop() {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	mld.earlyStop = false
}

// SetLayerWeight 设置层权重。委托给 PCCM 模型（单一真源），保证生产默认
// 走 PCCM 时调用方设置的权重真正生效；此前只改遗留的 weights 后备映射，
// 导致该 API 在生产路径上静默失效。
func (mld *MultiLayerDetector) SetLayerWeight(layerID int, weight float64) {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	// 同步保留后备映射，使 DisablePCCM 的旧加权路径行为一致。
	mld.weights[layerID] = weight
	if mld.pccmModel != nil {
		mld.pccmModel.SetLayerWeight(layerID, weight)
	}
}

// GetLayerWeight 获取层权重。优先从 PCCM 模型（单一真源）读取。
func (mld *MultiLayerDetector) GetLayerWeight(layerID int) float64 {
	mld.mu.RLock()
	defer mld.mu.RUnlock()
	if mld.pccmModel != nil {
		return mld.pccmModel.GetLayerWeight(layerID)
	}
	return mld.weights[layerID]
}

// 🆕 EnablePCCM 启用PCCM模型
func (mld *MultiLayerDetector) EnablePCCM() {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	mld.usePCCM = true
}

// 🆕 DisablePCCM 禁用PCCM模型
func (mld *MultiLayerDetector) DisablePCCM() {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	mld.usePCCM = false
}

// 🆕 EnableCASIA 启用CASIA算法
func (mld *MultiLayerDetector) EnableCASIA() {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	mld.useCASIA = true
}

// 🆕 DisableCASIA 禁用CASIA算法
func (mld *MultiLayerDetector) DisableCASIA() {
	mld.mu.Lock()
	defer mld.mu.Unlock()
	mld.useCASIA = false
}

// GetConfiguration returns a stable snapshot for audit and evaluation output.
func (mld *MultiLayerDetector) GetConfiguration() MultiLayerConfiguration {
	mld.mu.RLock()
	defer mld.mu.RUnlock()
	return MultiLayerConfiguration{
		PCCMEnabled:  mld.usePCCM,
		CASIAEnabled: mld.useCASIA,
		EarlyStop:    mld.earlyStop,
		PCCM:         clonePCCMSecurityConfig(mld.pccmConfig),
		CASIA:        mld.casiaAlgorithm.GetConfiguration(),
	}
}

func clonePCCMSecurityConfig(source PCCMSecurityConfig) PCCMSecurityConfig {
	cloned := source
	cloned.LayerWeights = make(map[int]float64, len(source.LayerWeights))
	for layerID, weight := range source.LayerWeights {
		cloned.LayerWeights[layerID] = weight
	}
	return cloned
}

// 🆕 GetPCCMModel 获取PCCM模型（用于调优）
func (mld *MultiLayerDetector) GetPCCMModel() *ProgressiveConfidenceModel {
	return mld.pccmModel
}

// 🆕 GetCASIAAlgorithm 获取CASIA算法（用于调优）
func (mld *MultiLayerDetector) GetCASIAAlgorithm() *ContextAwareSensitiveInfoAlgorithm {
	return mld.casiaAlgorithm
}
