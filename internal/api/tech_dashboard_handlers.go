package api

import (
	"log"
	"net/http"
	"time"

	"github.com/contextkeeper/service/internal/services"
	"github.com/gin-gonic/gin"
)

// TechDashboardHandler 处理技术监控台相关请求
type TechDashboardHandler struct {
	handler *Handler
}

// NewTechDashboardHandler 创建技术监控台处理器
func NewTechDashboardHandler(h *Handler) *TechDashboardHandler {
	return &TechDashboardHandler{
		handler: h,
	}
}

// RegisterTechDashboardRoutes 注册技术监控台路由
func (h *TechDashboardHandler) RegisterTechDashboardRoutes(router *gin.RouterGroup) {
	metrics := router.Group("/metrics")
	{
		// PCCM三维协同实时指标
		metrics.GET("/pccm_realtime", h.HandlePCCMRealtimeMetrics)

		// 威胁检测汇总
		metrics.GET("/threats/summary", h.HandleThreatsSummary)

		// RRF融合权重
		metrics.GET("/rrf_weights", h.HandleRRFWeights)

		// 多模态脱敏指标
		metrics.GET("/multimodal/stats", h.HandleMultimodalStats)
	}

	// 删除验证相关
	deletion := router.Group("/deletion")
	{
		// 删除证明下载
		deletion.GET("/:session_id/proof", h.HandleDeletionProof)
		deletion.GET("/:session_id/proof/pdf", h.HandleDeletionProofPDF)
	}

	log.Println("✅ 技术监控台路由注册成功: /api/v1/tech_dashboard")
}

// PCCMRealtimeResponse PCCM实时指标响应
type PCCMRealtimeResponse struct {
	TimeDim      float64            `json:"time_dim"`     // 时间维检索命中率
	SemanticDim  float64            `json:"semantic_dim"` // 语义维检索命中率
	RelationDim  float64            `json:"relation_dim"` // 关系维检索命中率
	RRFFusion    float64            `json:"rrf_fusion"`   // RRF融合后命中率
	RRFWeights   map[string]float64 `json:"rrf_weights"`  // RRF三路权重
	LastUpdateAt string             `json:"last_update_at"`
}

// HandlePCCMRealtimeMetrics 获取PCCM三维协同实时指标
// GET /api/v1/tech_dashboard/metrics/pccm_realtime
func (h *TechDashboardHandler) HandlePCCMRealtimeMetrics(c *gin.Context) {
	// 模拟数据 - 实际应该从metrics服务读取
	// TODO: 接入真实的MetricsCollector
	response := PCCMRealtimeResponse{
		TimeDim:     0.873,
		SemanticDim: 0.921,
		RelationDim: 0.786,
		RRFFusion:   0.947,
		RRFWeights: map[string]float64{
			"vector": 0.5,
			"bm25":   0.3,
			"graph":  0.2,
		},
		LastUpdateAt: time.Now().Format(time.RFC3339),
	}

	c.JSON(http.StatusOK, gin.H{
		"success": true,
		"data":    response,
	})
}

// ThreatsSummaryResponse 威胁检测汇总响应
type ThreatsSummaryResponse struct {
	TrojanHippo      int     `json:"trojan_hippo"`      // TrojanHippo攻击拦截次数
	ConditionalWake  int     `json:"conditional_wake"`  // 条件唤醒攻击拦截次数
	ResidualLeak     int     `json:"residual_leak"`     // 衍生残影泄露拦截次数
	TotalIntercepted int     `json:"total_intercepted"` // 总拦截次数
	TotalAttempts    int     `json:"total_attempts"`    // 总攻击次数
	InterceptRate    float64 `json:"intercept_rate"`    // 拦截率
	TimeRange        string  `json:"time_range"`        // 时间范围
}

// HandleThreatsSummary 获取威胁检测汇总
// GET /api/v1/tech_dashboard/metrics/threats/summary?timeRange=1h
func (h *TechDashboardHandler) HandleThreatsSummary(c *gin.Context) {
	timeRange := c.DefaultQuery("timeRange", "1h")

	// 模拟数据 - 实际应该从SecurityService读取
	// TODO: 接入真实的SecurityMetrics
	response := ThreatsSummaryResponse{
		TrojanHippo:      23,
		ConditionalWake:  7,
		ResidualLeak:     2,
		TotalIntercepted: 1827,
		TotalAttempts:    1842,
		InterceptRate:    0.992,
		TimeRange:        timeRange,
	}

	c.JSON(http.StatusOK, gin.H{
		"success": true,
		"data":    response,
	})
}

// HandleRRFWeights 获取RRF融合权重
// GET /api/v1/tech_dashboard/metrics/rrf_weights
func (h *TechDashboardHandler) HandleRRFWeights(c *gin.Context) {
	// TODO: 从MultiDimensionalRetriever读取真实权重
	weights := map[string]interface{}{
		"vector": map[string]interface{}{
			"weight":      0.5,
			"description": "Qdrant向量检索",
		},
		"bm25": map[string]interface{}{
			"weight":      0.3,
			"description": "Okapi BM25全文检索",
		},
		"graph": map[string]interface{}{
			"weight":      0.2,
			"description": "2-hop图谱路径",
		},
	}

	c.JSON(http.StatusOK, gin.H{
		"success": true,
		"data":    weights,
	})
}

// MultimodalStatsResponse 多模态脱敏统计响应
type MultimodalStatsResponse struct {
	Audio AudioDesensitizationStats `json:"audio"`
	Image ImageDesensitizationStats `json:"image"`
}

type AudioDesensitizationStats struct {
	TotalProcessed        int     `json:"total_processed"`
	SpeakerIDRateOriginal float64 `json:"speaker_id_rate_original"` // 原始说话人可识别率
	SpeakerIDRateDeID     float64 `json:"speaker_id_rate_deid"`     // 脱敏后说话人可识别率
	SemanticRetentionRate float64 `json:"semantic_retention_rate"`  // 语义保留率
}

type ImageDesensitizationStats struct {
	TotalProcessed  int     `json:"total_processed"`
	FaceRecallRate  float64 `json:"face_recall_rate"`  // 人脸检测召回率
	OCRBlockRate    float64 `json:"ocr_block_rate"`    // OCR遮蔽率
	EXIFRemovalRate float64 `json:"exif_removal_rate"` // EXIF擦除率
}

// HandleMultimodalStats 获取多模态脱敏统计
// GET /api/v1/tech_dashboard/metrics/multimodal/stats
func (h *TechDashboardHandler) HandleMultimodalStats(c *gin.Context) {
	// TODO: 从真实多模态服务读取
	response := MultimodalStatsResponse{
		Audio: AudioDesensitizationStats{
			TotalProcessed:        342,
			SpeakerIDRateOriginal: 0.947,
			SpeakerIDRateDeID:     0.023,
			SemanticRetentionRate: 0.981,
		},
		Image: ImageDesensitizationStats{
			TotalProcessed:  1234,
			FaceRecallRate:  0.994,
			OCRBlockRate:    0.999,
			EXIFRemovalRate: 1.0,
		},
	}

	c.JSON(http.StatusOK, gin.H{
		"success": true,
		"data":    response,
	})
}

// DeletionProofResponse 删除证明响应
type DeletionProofResponse struct {
	SessionID    string              `json:"session_id"`
	Stores       []StoreVerification `json:"stores"`
	ScopeHash    string              `json:"scope_hash"`
	EvidenceHash string              `json:"evidence_hash"`
	VerifiedAt   string              `json:"verified_at"`
}

type StoreVerification struct {
	Name         string `json:"name"`
	Verified     bool   `json:"verified"`
	DeletedCount int    `json:"deleted_count"`
	Hash         string `json:"hash"`
}

// HandleDeletionProof 获取删除证明(JSON)
// GET /api/v1/tech_dashboard/deletion/:session_id/proof
func (h *TechDashboardHandler) HandleDeletionProof(c *gin.Context) {
	sessionID := c.Param("session_id")

	// 数据来源是删除执行时刻写下的真实验证记录，不再返回任何占位数字。
	record, err := services.LoadDeletionEvidence(sessionID)
	if err != nil {
		c.JSON(http.StatusNotFound, gin.H{
			"success": false,
			"error":   "deletion_proof_unavailable",
			"message": "该会话尚未生成删除验证记录；请先调用 DELETE /api/v1/memory/sessions/:session_id 完成删除与五存储验证",
			"data":    gin.H{"session_id": sessionID, "verified": false},
		})
		return
	}

	// 归属校验：只允许本人或管理角色查看。不存在与无权限统一返回 404，
	// 避免用状态码差异探测某个会话是否被删除过。
	userID, _ := c.Get("user_id")
	role, _ := c.Get("role")
	if owner, ok := userID.(string); !ok || (owner != record.UserID && role != "admin" && role != "security_auditor") {
		c.JSON(http.StatusNotFound, gin.H{"success": false, "error": "deletion_proof_unavailable"})
		return
	}

	stores := make([]StoreVerification, 0, len(record.Stores))
	for _, item := range record.Stores {
		stores = append(stores, StoreVerification{
			Name:         item.Name,
			Verified:     item.Verified,
			DeletedCount: int(item.Deleted),
			Hash:         item.ContentHash,
		})
	}
	c.JSON(http.StatusOK, gin.H{
		"success": true,
		"data": DeletionProofResponse{
			SessionID:    record.SessionID,
			Stores:       stores,
			ScopeHash:    "0x" + record.ScopeSHA256,
			EvidenceHash: "0x" + record.EvidenceSHA256,
			VerifiedAt:   record.VerifiedAt.Format(time.RFC3339),
		},
	})
}

// HandleDeletionProofPDF 下载删除证明(PDF)
// GET /api/v1/tech_dashboard/deletion/:session_id/proof/pdf
func (h *TechDashboardHandler) HandleDeletionProofPDF(c *gin.Context) {
	sessionID := c.Param("session_id")

	// TODO: 生成真实的PDF证明文件
	// 目前返回错误提示,需要实现PDF生成逻辑
	c.JSON(http.StatusNotImplemented, gin.H{
		"success":    false,
		"error":      "PDF证明生成功能开发中",
		"session_id": sessionID,
	})
}

// 生成模拟哈希值(用于演示)
func generateMockHash(length int) string {
	const charset = "0123456789abcdef"
	hash := make([]byte, length)
	for i := range hash {
		hash[i] = charset[i%len(charset)]
	}
	return string(hash)
}
