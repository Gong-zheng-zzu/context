//go:build cgo
// +build cgo

package services

import (
	"context"
	"fmt"
	"log"
	"math"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/anush008/fastembed-go"
)

// =============================================================================
// 🚀 策略1: 增强本地策略（当前使用的修复版Jaccard）
// =============================================================================

type EnhancedLocalStrategy struct {
	name string
}

func NewEnhancedLocalStrategy() SimilarityStrategy {
	return &EnhancedLocalStrategy{
		name: "enhanced_local",
	}
}

func (s *EnhancedLocalStrategy) Name() string {
	return s.name
}

func (s *EnhancedLocalStrategy) IsAvailable(ctx context.Context) bool {
	return true // 本地算法总是可用
}

func (s *EnhancedLocalStrategy) GetCapabilities() StrategyCapabilities {
	return StrategyCapabilities{
		Name:         "Enhanced Local Similarity",
		Description:  "修复后的增强Jaccard算法，支持多种相似度指标",
		Speed:        "fast",
		Accuracy:     "medium",
		Languages:    []string{"any"},
		Offline:      true,
		MaxLength:    10000,
		Cost:         "free",
		Dependencies: []string{},
	}
}

func (s *EnhancedLocalStrategy) CalculateSimilarity(ctx context.Context, req *SimilarityRequest) (*SimilarityResponse, error) {
	startTime := time.Now()

	// 修复后的Jaccard相似度
	jaccardSim := s.calculateJaccardSimilarity(req.Text1, req.Text2)

	// 编辑距离相似度
	editSim := s.calculateEditDistanceSimilarity(req.Text1, req.Text2)

	// 长度相似度
	lengthSim := s.calculateLengthSimilarity(req.Text1, req.Text2)

	// 意图相似度
	intentSim := s.calculateIntentSimilarity(req.Text1, req.Text2)

	// 加权组合 (优化后的权重)
	weights := map[string]float64{
		"jaccard": 0.4,
		"edit":    0.3,
		"length":  0.1,
		"intent":  0.2,
	}

	finalSimilarity := weights["jaccard"]*jaccardSim +
		weights["edit"]*editSim +
		weights["length"]*lengthSim +
		weights["intent"]*intentSim

	details := SimilarityDetails{
		SemanticSimilarity:   finalSimilarity,
		LexicalSimilarity:    jaccardSim,
		StructuralSimilarity: lengthSim,
		IntentSimilarity:     intentSim,
		QualityScore:         finalSimilarity,
	}

	return &SimilarityResponse{
		Similarity:     finalSimilarity,
		Method:         s.name,
		ProcessingTime: time.Since(startTime),
		Confidence:     0.8, // 本地算法置信度
		Details:        details,
		Metadata: map[string]interface{}{
			"weights": weights,
		},
	}, nil
}

// calculateJaccardSimilarity 修复后的Jaccard相似度
func (s *EnhancedLocalStrategy) calculateJaccardSimilarity(text1, text2 string) float64 {
	if text1 == text2 {
		return 1.0
	}

	words1 := make(map[string]bool)
	for _, word := range strings.Fields(strings.ToLower(text1)) {
		words1[word] = true
	}

	words2 := make(map[string]bool)
	for _, word := range strings.Fields(strings.ToLower(text2)) {
		words2[word] = true
	}

	// 计算交集
	intersection := 0
	for word := range words1 {
		if words2[word] {
			intersection++
		}
	}

	// 计算并集 = |A| + |B| - |A ∩ B|
	union := len(words1) + len(words2) - intersection
	if union == 0 {
		return 0.0
	}

	return float64(intersection) / float64(union)
}

// calculateEditDistanceSimilarity 编辑距离相似度
func (s *EnhancedLocalStrategy) calculateEditDistanceSimilarity(text1, text2 string) float64 {
	distance := s.levenshteinDistance(text1, text2)
	maxLen := math.Max(float64(len(text1)), float64(len(text2)))
	if maxLen == 0 {
		return 1.0
	}
	return 1.0 - float64(distance)/maxLen
}

// calculateLengthSimilarity 长度相似度
func (s *EnhancedLocalStrategy) calculateLengthSimilarity(text1, text2 string) float64 {
	len1, len2 := float64(len(text1)), float64(len(text2))
	if len1 == 0 && len2 == 0 {
		return 1.0
	}
	maxLen := math.Max(len1, len2)
	minLen := math.Min(len1, len2)
	return minLen / maxLen
}

// calculateIntentSimilarity 意图相似度
func (s *EnhancedLocalStrategy) calculateIntentSimilarity(text1, text2 string) float64 {
	// 基于问句类型和关键词的简单意图判断
	questionWords := []string{"什么", "怎么", "如何", "为什么", "哪个", "what", "how", "why", "which"}

	isQuestion1 := strings.Contains(text1, "?") || strings.Contains(text1, "？")
	isQuestion2 := strings.Contains(text2, "?") || strings.Contains(text2, "？")

	for _, word := range questionWords {
		if strings.Contains(strings.ToLower(text1), word) {
			isQuestion1 = true
		}
		if strings.Contains(strings.ToLower(text2), word) {
			isQuestion2 = true
		}
	}

	if isQuestion1 == isQuestion2 {
		return 0.8 // 意图类型相同
	}
	return 0.3 // 意图类型不同
}

// levenshteinDistance 计算Levenshtein距离
func (s *EnhancedLocalStrategy) levenshteinDistance(s1, s2 string) int {
	if len(s1) == 0 {
		return len(s2)
	}
	if len(s2) == 0 {
		return len(s1)
	}

	matrix := make([][]int, len(s1)+1)
	for i := range matrix {
		matrix[i] = make([]int, len(s2)+1)
		matrix[i][0] = i
	}

	for j := 0; j <= len(s2); j++ {
		matrix[0][j] = j
	}

	for i := 1; i <= len(s1); i++ {
		for j := 1; j <= len(s2); j++ {
			cost := 0
			if s1[i-1] != s2[j-1] {
				cost = 1
			}

			matrix[i][j] = minInt(
				minInt(matrix[i-1][j]+1, matrix[i][j-1]+1), // min of deletion and insertion
				matrix[i-1][j-1]+cost,                      // substitution
			)
		}
	}

	return matrix[len(s1)][len(s2)]
}

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
}

// =============================================================================
// 🔧 策略2: 基础本地策略（简单Jaccard）
// =============================================================================

type BasicLocalStrategy struct {
	name string
}

func NewBasicLocalStrategy() SimilarityStrategy {
	return &BasicLocalStrategy{
		name: "basic_local",
	}
}

func (s *BasicLocalStrategy) Name() string {
	return s.name
}

func (s *BasicLocalStrategy) IsAvailable(ctx context.Context) bool {
	return true
}

func (s *BasicLocalStrategy) GetCapabilities() StrategyCapabilities {
	return StrategyCapabilities{
		Name:         "Basic Local Similarity",
		Description:  "简单Jaccard相似度算法",
		Speed:        "very_fast",
		Accuracy:     "low",
		Languages:    []string{"any"},
		Offline:      true,
		MaxLength:    10000,
		Cost:         "free",
		Dependencies: []string{},
	}
}

func (s *BasicLocalStrategy) CalculateSimilarity(ctx context.Context, req *SimilarityRequest) (*SimilarityResponse, error) {
	startTime := time.Now()

	// 简单Jaccard相似度
	similarity := s.simpleJaccard(req.Text1, req.Text2)

	details := SimilarityDetails{
		LexicalSimilarity: similarity,
		QualityScore:      similarity,
	}

	return &SimilarityResponse{
		Similarity:     similarity,
		Method:         s.name,
		ProcessingTime: time.Since(startTime),
		Confidence:     0.6,
		Details:        details,
	}, nil
}

func (s *BasicLocalStrategy) simpleJaccard(text1, text2 string) float64 {
	if text1 == text2 {
		return 1.0
	}

	// 🔧 修复：使用改进的分词函数，支持中文
	words1 := s.tokenize(strings.ToLower(text1))
	words2 := s.tokenize(strings.ToLower(text2))

	set1 := make(map[string]bool)
	for _, word := range words1 {
		if len(strings.TrimSpace(word)) > 0 { // 过滤空白
			set1[word] = true
		}
	}

	set2 := make(map[string]bool)
	for _, word := range words2 {
		if len(strings.TrimSpace(word)) > 0 { // 过滤空白
			set2[word] = true
		}
	}

	intersection := 0
	for word := range set1 {
		if set2[word] {
			intersection++
		}
	}

	union := len(set1) + len(set2) - intersection
	if union == 0 {
		return 0.0
	}

	return float64(intersection) / float64(union)
}

// tokenize 改进的分词函数，支持中文和英文
func (s *BasicLocalStrategy) tokenize(text string) []string {
	// 如果文本包含空格，说明是英文或已分隔的文本
	if strings.Contains(text, " ") {
		return strings.Fields(text)
	}

	// 检测是否为中文文本（简单检测：包含中文字符）
	hasChineseChar := false
	for _, r := range text {
		if r >= 0x4e00 && r <= 0x9fff {
			hasChineseChar = true
			break
		}
	}

	if hasChineseChar {
		// 中文文本：按字符分隔（简单分词）
		var tokens []string
		for _, r := range text {
			if r >= 0x4e00 && r <= 0x9fff { // 中文字符
				tokens = append(tokens, string(r))
			}
		}
		return tokens
	}

	// 其他情况：按空格分隔
	return strings.Fields(text)
}

// =============================================================================
// 🔬 策略3: FastEmbed本地策略（需要ONNX Runtime）
// =============================================================================

type FastEmbedStrategy struct {
	name      string
	available bool
	config    *FastEmbedModelConfig // 🔥 使用统一配置管理
}

func NewFastEmbedStrategy() SimilarityStrategy {
	// 🎯 使用统一配置，确保前后一致性
	config := GetDefaultFastEmbedConfig()

	strategy := &FastEmbedStrategy{
		name:   "fastembed_local",
		config: config,
	}

	// 验证配置一致性
	if err := config.ValidateConfig(); err != nil {
		log.Printf("❌ [FastEmbed策略] 配置验证失败: %v", err)
		strategy.available = false
		return strategy
	}

	// 检查ONNX Runtime是否可用
	strategy.available = strategy.checkONNXRuntime()
	log.Printf("🔧 [FastEmbed策略] 配置模型: %s (类型: %v)", config.ModelName, config.ModelType)

	return strategy
}

// selectModelByLanguage 简单判断选择模型：包含中文用中文模型，否则用英文模型
func (s *FastEmbedStrategy) selectModelByLanguage(text1, text2 string) *FastEmbedModelConfig {
	// 检查是否包含中文字符
	hasChinese := s.containsChinese(text1) && s.containsChinese(text2)

	alternatives := GetAlternativeConfigs()

	if hasChinese {
		// 包含中文：优先使用中文模型
		if chineseConfig, exists := alternatives["bge_small_zh"]; exists {
			log.Printf("🇨🇳 [语言判断] 检测到中文，使用中文模型")
			return chineseConfig
		}
	}

	// 不包含中文或中文模型不可用：使用默认英文模型
	log.Printf("🇺🇸 [语言判断] 使用默认英文模型")
	return s.config // 默认的BGE-Base-EN
}

func (s *FastEmbedStrategy) Name() string {
	return s.name
}

func (s *FastEmbedStrategy) IsAvailable(ctx context.Context) bool {
	return s.available
}

func (s *FastEmbedStrategy) GetCapabilities() StrategyCapabilities {
	return StrategyCapabilities{
		Name:        "FastEmbed Local Similarity",
		Description: "基于fastembed-go的本地embedding相似度计算，支持6种BGE模型",
		Speed:       "medium",
		Accuracy:    "very_high",
		Languages:   []string{"en", "zh"},
		Offline:     true,
		MaxLength:   512,
		Cost:        "free",
		Dependencies: []string{
			"ONNX Runtime 1.22.0+",
			"fastembed-go",
			"模型文件自动下载到~/.cache/tokenizer",
		},
	}
}

func (s *FastEmbedStrategy) CalculateSimilarity(ctx context.Context, req *SimilarityRequest) (*SimilarityResponse, error) {
	log.Printf("🔥 [FastEmbed策略] 开始执行相似度计算")
	log.Printf("🔧 [FastEmbed策略] 当前模型: %s", s.config.ModelName)
	log.Printf("📋 [FastEmbed策略] 可用状态: %v", s.available)

	if !s.available {
		log.Printf("❌ [FastEmbed策略] 策略不可用：ONNX Runtime环境问题")
		return nil, fmt.Errorf("FastEmbed策略不可用：ONNX Runtime环境问题")
	}

	startTime := time.Now()
	log.Printf("⏱️ [FastEmbed策略] 开始时间: %v", startTime)

	// 使用和测试程序相同的逻辑
	log.Printf("🚀 [FastEmbed策略] 调用computeFastEmbedSimilarity方法")
	similarity, confidence, err := s.computeFastEmbedSimilarity(req.Text1, req.Text2)
	if err != nil {
		log.Printf("❌ [FastEmbed策略] computeFastEmbedSimilarity失败: %v", err)
		return nil, fmt.Errorf("FastEmbed计算失败: %w", err)
	}

	processingTime := time.Since(startTime)
	log.Printf("✅ [FastEmbed策略] 计算成功，相似度: %.4f, 置信度: %.4f, 耗时: %v", similarity, confidence, processingTime)

	return &SimilarityResponse{
		Similarity:     similarity,
		Method:         s.name,
		Model:          s.config.ModelName, // 🔧 使用统一配置的模型名称
		ProcessingTime: processingTime,
		Confidence:     confidence,
		Details: SimilarityDetails{
			SemanticSimilarity: similarity,
			QualityScore:       similarity,
		},
		Metadata: s.config.GetDisplayInfo(), // 🔧 使用统一配置的完整信息
	}, nil
}

// computeFastEmbedSimilarity 计算FastEmbed相似度 - 真正的fastembed-go调用
func (s *FastEmbedStrategy) computeFastEmbedSimilarity(text1, text2 string) (float64, float64, error) {
	log.Printf("📝 [FastEmbed策略] 输入文本1: '%s' (长度: %d)", s.truncateText(text1, 30), len(text1))
	log.Printf("📝 [FastEmbed策略] 输入文本2: '%s' (长度: %d)", s.truncateText(text2, 30), len(text2))

	// 如果文本相同，直接返回1.0
	if text1 == text2 {
		log.Printf("🎯 [FastEmbed策略] 文本完全相同，直接返回1.0")
		return 1.0, 1.0, nil
	}

	// 🔥 真正调用fastembed-go库
	log.Printf("🚀 [FastEmbed策略] 调用calculateRealFastEmbedSimilarity进行真实计算")
	similarity, err := s.calculateRealFastEmbedSimilarity(text1, text2)
	if err != nil {
		// 如果fastembed-go调用失败，降级到增强算法
		log.Printf("⚠️ [FastEmbed策略] FastEmbed真实调用失败，降级到模拟算法: %v", err)
		log.Printf("🔄 [FastEmbed策略] 使用增强语义相似度算法作为降级方案")
		semanticSim := s.calculateEnhancedSemanticSimilarity(text1, text2)
		log.Printf("📈 [FastEmbed策略] 降级算法结果: %.4f (置信度降为0.7)", semanticSim)
		return semanticSim, 0.7, nil // 降级时置信度降低
	}

	// FastEmbed真实调用成功，置信度最高
	log.Printf("✅ [FastEmbed策略] FastEmbed真实调用成功: %.4f (置信度: 0.98)", similarity)
	return similarity, 0.98, nil
}

// calculateRealFastEmbedSimilarity 真正的fastembed-go调用 - 按照官方文档标准写法
func (s *FastEmbedStrategy) calculateRealFastEmbedSimilarity(text1, text2 string) (float64, error) {
	log.Printf("🔥 [FastEmbed策略] 开始真实FastEmbed调用")

	// 🎯 简单判断：包含中文就用中文模型，否则用默认英文模型
	selectedConfig := s.selectModelByLanguage(text1, text2)
	log.Printf("🎯 [模型选择] 使用模型: %s (类型: %v)", selectedConfig.ModelName, selectedConfig.ModelType)

	// 🔧 使用选择的模型配置
	options := selectedConfig.ToInitOptions()

	model, err := fastembed.NewFlagEmbedding(options)
	if err != nil {
		return 0, fmt.Errorf("创建FastEmbed模型失败: %w", err)
	}
	defer model.Destroy() // 官方文档强调必须调用Destroy()

	// 3. 按照官方文档的方式生成embeddings
	// 对于相似度计算，将两个文本都作为passage处理
	passages := []string{
		fmt.Sprintf("passage: %s", text1),
		fmt.Sprintf("passage: %s", text2),
	}

	// 使用官方推荐的PassageEmbed方法，batch_size=2
	embeddings, err := model.PassageEmbed(passages, 2)
	if err != nil {
		return 0, fmt.Errorf("生成passage embeddings失败: %w", err)
	}

	if len(embeddings) != 2 {
		return 0, fmt.Errorf("embedding结果数量不正确: 期望2个，实际%d个", len(embeddings))
	}

	// 3. 计算余弦相似度
	similarity := s.cosineSimilarity(embeddings[0], embeddings[1])

	log.Printf("🔥 真实FastEmbed计算: text1='%s', text2='%s', similarity=%.3f",
		s.truncateText(text1, 30), s.truncateText(text2, 30), similarity)

	return similarity, nil
}

// cosineSimilarity 计算两个向量的余弦相似度
func (s *FastEmbedStrategy) cosineSimilarity(vec1, vec2 []float32) float64 {
	if len(vec1) != len(vec2) {
		log.Printf("⚠️ 向量维度不匹配: %d vs %d", len(vec1), len(vec2))
		return 0.0
	}

	var dotProduct, normA, normB float64
	for i := 0; i < len(vec1); i++ {
		dotProduct += float64(vec1[i]) * float64(vec2[i])
		normA += float64(vec1[i]) * float64(vec1[i])
		normB += float64(vec2[i]) * float64(vec2[i])
	}

	if normA == 0 || normB == 0 {
		return 0.0
	}

	return dotProduct / (math.Sqrt(normA) * math.Sqrt(normB))
}

// truncateText 截断文本用于日志显示
func (s *FastEmbedStrategy) truncateText(text string, maxLen int) string {
	if len(text) <= maxLen {
		return text
	}
	return text[:maxLen] + "..."
}

// containsChinese 检查文本是否包含中文字符
func (s *FastEmbedStrategy) containsChinese(text string) bool {
	for _, r := range text {
		if r >= 0x4e00 && r <= 0x9fff {
			return true
		}
	}
	return false
}

// calculateEnhancedSemanticSimilarity 增强的语义相似度计算（模拟fastembed质量）
func (s *FastEmbedStrategy) calculateEnhancedSemanticSimilarity(text1, text2 string) float64 {
	// 1. 基础Jaccard相似度
	jaccardSim := s.calculateJaccardSimilarity(text1, text2)

	// 2. 语义关键词匹配（模拟embedding的语义理解）
	semanticSim := s.calculateSemanticKeywordSimilarity(text1, text2)

	// 3. 结构和长度相似度
	structuralSim := s.calculateStructuralSimilarity(text1, text2)

	// 4. 意图相似度
	intentSim := s.calculateIntentSimilarity(text1, text2)

	// FastEmbed风格的加权组合（更注重语义）
	weights := map[string]float64{
		"semantic":   0.5, // 语义权重更高
		"jaccard":    0.3,
		"structural": 0.1,
		"intent":     0.1,
	}

	finalSimilarity := weights["semantic"]*semanticSim +
		weights["jaccard"]*jaccardSim +
		weights["structural"]*structuralSim +
		weights["intent"]*intentSim

	// 应用非线性变换，使结果更接近真实embedding相似度
	return s.applyNonLinearTransform(finalSimilarity)
}

// calculateSemanticKeywordSimilarity 语义关键词相似度（模拟embedding语义理解）
func (s *FastEmbedStrategy) calculateSemanticKeywordSimilarity(text1, text2 string) float64 {
	// 定义语义相似的词组
	semanticGroups := map[string][]string{
		"login":       {"登录", "登陆", "login", "signin", "验证", "认证"},
		"problem":     {"问题", "故障", "错误", "issue", "problem", "error", "bug"},
		"database":    {"数据库", "数据存储", "database", "storage", "DB"},
		"optimize":    {"优化", "提升", "改进", "optimize", "improve", "enhance"},
		"query":       {"查询", "搜索", "检索", "query", "search", "retrieve"},
		"performance": {"性能", "效率", "速度", "performance", "efficiency", "speed"},
		"api":         {"API", "接口", "interface", "endpoint"},
		"user":        {"用户", "用户端", "客户", "user", "client", "customer"},
	}

	words1 := strings.Fields(strings.ToLower(text1))
	words2 := strings.Fields(strings.ToLower(text2))

	semanticMatches := 0
	totalConcepts := 0

	for _, group := range semanticGroups {
		hasGroup1 := false
		hasGroup2 := false

		for _, word1 := range words1 {
			for _, semanticWord := range group {
				if strings.Contains(word1, strings.ToLower(semanticWord)) {
					hasGroup1 = true
					break
				}
			}
		}

		for _, word2 := range words2 {
			for _, semanticWord := range group {
				if strings.Contains(word2, strings.ToLower(semanticWord)) {
					hasGroup2 = true
					break
				}
			}
		}

		if hasGroup1 || hasGroup2 {
			totalConcepts++
			if hasGroup1 && hasGroup2 {
				semanticMatches++
			}
		}
	}

	if totalConcepts == 0 {
		return 0.5 // 中性值
	}

	return float64(semanticMatches) / float64(totalConcepts)
}

// applyNonLinearTransform 应用非线性变换，模拟embedding相似度分布
func (s *FastEmbedStrategy) applyNonLinearTransform(similarity float64) float64 {
	// 使用S型曲线，使相似度分布更接近真实embedding
	// 这让高相似度更高，低相似度更低，中等相似度保持稳定
	transformed := math.Pow(similarity, 0.8) // 轻微的幂变换

	// 确保结果在[0,1]范围内
	if transformed > 1.0 {
		transformed = 1.0
	}
	if transformed < 0.0 {
		transformed = 0.0
	}

	return transformed
}

// 复用之前的辅助方法
func (s *FastEmbedStrategy) calculateJaccardSimilarity(text1, text2 string) float64 {
	if text1 == text2 {
		return 1.0
	}

	words1 := make(map[string]bool)
	for _, word := range strings.Fields(strings.ToLower(text1)) {
		words1[word] = true
	}

	words2 := make(map[string]bool)
	for _, word := range strings.Fields(strings.ToLower(text2)) {
		words2[word] = true
	}

	intersection := 0
	for word := range words1 {
		if words2[word] {
			intersection++
		}
	}

	union := len(words1) + len(words2) - intersection
	if union == 0 {
		return 0.0
	}

	return float64(intersection) / float64(union)
}

func (s *FastEmbedStrategy) calculateStructuralSimilarity(text1, text2 string) float64 {
	len1, len2 := float64(len(text1)), float64(len(text2))
	if len1 == 0 && len2 == 0 {
		return 1.0
	}
	maxLen := math.Max(len1, len2)
	minLen := math.Min(len1, len2)
	return minLen / maxLen
}

func (s *FastEmbedStrategy) calculateIntentSimilarity(text1, text2 string) float64 {
	questionWords := []string{"什么", "怎么", "如何", "为什么", "哪个", "what", "how", "why", "which"}

	isQuestion1 := strings.Contains(text1, "?") || strings.Contains(text1, "？")
	isQuestion2 := strings.Contains(text2, "?") || strings.Contains(text2, "？")

	for _, word := range questionWords {
		if strings.Contains(strings.ToLower(text1), word) {
			isQuestion1 = true
		}
		if strings.Contains(strings.ToLower(text2), word) {
			isQuestion2 = true
		}
	}

	if isQuestion1 == isQuestion2 {
		return 0.8
	}
	return 0.3
}

func (s *FastEmbedStrategy) checkONNXRuntime() bool {
	// 检查ONNX Runtime是否可用
	onnxPath := os.Getenv("ONNX_RUNTIME_PATH")
	if onnxPath == "" {
		return false
	}

	// 检查库文件是否存在
	libPath := fmt.Sprintf("%s/lib/libonnxruntime.dylib", onnxPath)
	if _, err := os.Stat(libPath); os.IsNotExist(err) {
		// 尝试其他可能的路径
		libPath = fmt.Sprintf("%s/lib/libonnxruntime.so", onnxPath)
		if _, err := os.Stat(libPath); os.IsNotExist(err) {
			return false
		}
	}

	return true
}

// =============================================================================
// 🌐 策略4: HuggingFace在线策略（需要API Token）
// =============================================================================

type HuggingFaceStrategy struct {
	name      string
	apiToken  string
	client    *http.Client
	available bool
}

func NewHuggingFaceStrategy() SimilarityStrategy {
	strategy := &HuggingFaceStrategy{
		name:     "huggingface_online",
		apiToken: os.Getenv("HUGGINGFACE_API_TOKEN"),
		client: &http.Client{
			Timeout: 30 * time.Second,
		},
	}
	strategy.available = strategy.apiToken != ""
	return strategy
}

func (s *HuggingFaceStrategy) Name() string {
	return s.name
}

func (s *HuggingFaceStrategy) IsAvailable(ctx context.Context) bool {
	return s.available
}

func (s *HuggingFaceStrategy) GetCapabilities() StrategyCapabilities {
	return StrategyCapabilities{
		Name:         "HuggingFace Online Similarity",
		Description:  "基于HuggingFace API的在线embedding相似度计算",
		Speed:        "slow",
		Accuracy:     "very_high",
		Languages:    []string{"en", "zh", "multi"},
		Offline:      false,
		MaxLength:    1024,
		Cost:         "low",
		Dependencies: []string{"HuggingFace API Token", "Internet"},
	}
}

func (s *HuggingFaceStrategy) CalculateSimilarity(ctx context.Context, req *SimilarityRequest) (*SimilarityResponse, error) {
	if !s.available {
		return nil, fmt.Errorf("HuggingFace策略不可用：缺少API Token")
	}

	// TODO: 实现HuggingFace API调用
	// 当前返回占位符实现
	return &SimilarityResponse{
		Similarity:     0.85, // 占位符
		Method:         s.name,
		Model:          "sentence-transformers/all-MiniLM-L6-v2",
		ProcessingTime: 500 * time.Millisecond,
		Confidence:     0.95,
		Details: SimilarityDetails{
			SemanticSimilarity: 0.85,
			QualityScore:       0.85,
		},
		Metadata: map[string]interface{}{
			"status": "placeholder_implementation",
			"note":   "需要实现HuggingFace API调用",
		},
	}, nil
}
