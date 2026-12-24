//go:build http

package main

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/gin-contrib/cors"
	"github.com/gin-gonic/gin"

	"github.com/contextkeeper/service/internal/api"
	"github.com/contextkeeper/service/internal/config"
	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"github.com/contextkeeper/service/internal/llm"
	"github.com/contextkeeper/service/internal/middleware"
	"github.com/contextkeeper/service/internal/models"
	"github.com/contextkeeper/service/internal/security"
	// 该包在 init 阶段把「PCCM 校准产物加载」实现注册给 security 包。
	// 注册本身不改变任何默认行为：只有在显式设置 PCCM_CALIBRATION_ARTIFACT
	// 时才会被调用，未设置时配置来源与环境变量/默认值完全一致。
	_ "github.com/contextkeeper/service/internal/security/calibration"
	"github.com/contextkeeper/service/internal/services"
	"github.com/contextkeeper/service/internal/store"
	"github.com/contextkeeper/service/internal/utils"
	"github.com/contextkeeper/service/pkg/aliyun"
	"github.com/contextkeeper/service/pkg/vectorstore"
)

func main() {
	log.Println("启动 Context-Keeper Streamable HTTP MCP 服务器...")

	// 设置Streamable HTTP模式环境变量
	os.Setenv("HTTP_MODE", "true")
	os.Setenv("STREAMABLE_HTTP_MODE", "true")

	// HTTP模式：日志直接输出到标准输出（不再需要文件日志）
	// 这样云端部署时可以通过 docker logs 直接查看业务日志
	log.SetOutput(os.Stdout)
	log.SetFlags(log.LstdFlags | log.Lshortfile)
	log.Println("✅ HTTP模式：日志输出到标准输出（便于云端查看）")

	// 初始化TraceID系统
	utils.InitTraceIDSystem()

	// 初始化共享组件（🔥 修改：现在返回LLMDrivenContextService以支持LLM驱动智能功能）
	llmDrivenContextService, _, cancelCleanup := initializeServices()
	defer cancelCleanup()

	// 加载配置
	cfg := config.Load()

	// 设置Gin模式
	if getEnv("GIN_MODE", cfg.GinMode) == "debug" {
		gin.SetMode(gin.DebugMode)
	} else {
		gin.SetMode(gin.ReleaseMode)
	}

	// 创建Gin路由器
	router := gin.New()

	// 添加中间件
	// 访问日志中的 token/access_token 等查询参数统一脱敏，避免 WebSocket
	// 升级失败重试时把令牌写入日志。
	router.Use(gin.LoggerWithFormatter(func(param gin.LogFormatterParams) string {
		return fmt.Sprintf("[GIN] %v |%3d| %13v | %15s |%-7s %s\n",
			param.TimeStamp.Format("2006/01/02 - 15:04:05"),
			param.StatusCode,
			param.Latency,
			param.ClientIP,
			param.Method,
			middleware.RedactSensitiveQuery(param.Path),
		)
	}))
	router.Use(gin.Recovery())
	// 统一在响应返回前排空未读请求体，避免提前 4xx 拒绝在 Windows 触发 TCP RST。
	router.Use(middleware.EnsureRequestBodyDrained())
	// 🔥 【新增】添加TraceID中间件
	router.Use(utils.TraceIDMiddleware())

	// 配置CORS
	config_cors := cors.DefaultConfig()

	// 🔥 从环境变量读取允许的源（安全配置）；与 WebSocket 握手共用同一白名单。
	allowedOrigins, fromEnv := middleware.AllowedOriginsFromEnv()
	config_cors.AllowOrigins = allowedOrigins
	if fromEnv {
		log.Printf("✅ CORS配置: 使用环境变量指定的源: %v", config_cors.AllowOrigins)
	} else {
		log.Printf("⚠️ CORS配置: 使用开发环境默认源: %v", config_cors.AllowOrigins)
	}
	config_cors.AllowAllOrigins = false

	config_cors.AllowMethods = []string{"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
	config_cors.AllowHeaders = []string{"Origin", "Content-Length", "Content-Type", "Authorization", "Accept", "Cache-Control", "X-Requested-With", "Last-Event-ID", "X-Trace-ID"}
	config_cors.AllowCredentials = true
	config_cors.ExposeHeaders = []string{"Content-Length", "X-Trace-ID"}
	config_cors.MaxAge = 12 * time.Hour
	router.Use(cors.New(config_cors))

	// 🔥 【新逻辑】初始化向量存储工厂
	log.Println("🏭 [向量存储工厂] 开始初始化向量存储工厂...")
	factory, err := vectorstore.InitializeFactoryFromEnv()
	if err != nil {
		log.Printf("❌ [向量存储工厂] 工厂初始化失败: %v", err)
		log.Printf("⚠️ [向量存储工厂] 将回退到传统阿里云VectorService")

		// 回退到传统方式
		embeddingAPIURL := getEnv("EMBEDDING_API_URL", cfg.EmbeddingAPIURL)
		embeddingAPIKey := getEnv("EMBEDDING_API_KEY", cfg.EmbeddingAPIKey)
		vectorDBURL := getEnv("VECTOR_DB_URL", cfg.VectorDBURL)
		vectorDBAPIKey := getEnv("VECTOR_DB_API_KEY", cfg.VectorDBAPIKey)
		vectorDBCollection := getEnv("VECTOR_DB_COLLECTION", cfg.VectorDBCollection)
		vectorDBDimension := getIntEnv("VECTOR_DB_DIMENSION", cfg.VectorDBDimension)
		vectorDBMetric := getEnv("VECTOR_DB_METRIC", cfg.VectorDBMetric)
		similarityThreshold := getFloatEnv("SIMILARITY_THRESHOLD", cfg.SimilarityThreshold)

		// 检查用户仓库类型，只有在使用向量存储类型时才创建 vectorService
		userRepoType := os.Getenv("USER_REPOSITORY_TYPE")
		log.Printf("🔍 [调试] USER_REPOSITORY_TYPE环境变量: '%s'", userRepoType)

		var vectorService *aliyun.VectorService
		if userRepoType == "aliyun" || userRepoType == "" {
			// 只有在使用 aliyun 或未指定类型时才创建向量服务
			vectorService = aliyun.NewVectorService(
				embeddingAPIURL,
				embeddingAPIKey,
				vectorDBURL,
				vectorDBAPIKey,
				vectorDBCollection,
				vectorDBDimension,
				vectorDBMetric,
				similarityThreshold,
			)
			log.Printf("✅ [调试] 传统向量服务创建成功：vectorService非nil")
			log.Printf("🔍 [调试] 向量服务配置 - URL: %s, APIKey: %s, Collection: %s",
				vectorDBURL,
				"***"+vectorDBAPIKey[len(vectorDBAPIKey)-4:], // 只显示最后4位
				vectorDBCollection)
		} else {
			log.Printf("ℹ️ [调试] 使用 %s 用户仓库类型，不创建向量服务", userRepoType)
		}

		// 创建用户存储仓库（使用工厂模式）
		log.Printf("🏭 [调试] 开始创建用户存储仓库...")
		userRepository, err := services.CreateUserRepositoryWithAutoDetection(vectorService)
		if err != nil {
			log.Fatalf("创建用户存储仓库失败: %v", err)
		}
		log.Printf("✅ [调试] 用户存储仓库创建成功")

		// 初始化用户存储仓库
		if err := userRepository.InitRepository(); err != nil {
			log.Printf("警告：初始化用户存储仓库失败: %v", err)
		} else {
			log.Println("用户存储仓库初始化成功")
		}

		// 🔥 初始化安全服务
		log.Println("🔒 [安全服务] 初始化安全服务...")
		securityService, err := initSecurityService()
		if err != nil {
			log.Printf("⚠️ [安全服务] 初始化失败: %v，安全功能将不可用", err)
			securityService = nil
		} else {
			log.Println("✅ [安全服务] 安全服务初始化成功")
		}

		// 创建API处理器
		handler := api.NewHandler(llmDrivenContextService, vectorService, userRepository, cfg, securityService)

		// 注册路由并启动服务器
		setupRoutesAndStartServer(router, handler, cfg)
		return
	}

	// 🔥 【新逻辑】工厂初始化成功，获取当前配置的向量存储
	log.Println("✅ [向量存储工厂] 工厂初始化成功，获取当前向量存储实例...")

	currentVectorStore, err := factory.GetCurrentVectorStore()
	if err != nil {
		log.Printf("⚠️ [向量存储工厂] 获取当前向量存储失败: %v (HTTP模式继续运行)", err)
		// 使用默认的向量服务，不中断服务启动
		currentVectorStore = nil
	}

	// 检查向量存储类型
	vectorStoreType := getEnv("VECTOR_STORE_TYPE", cfg.VectorStoreType)
	log.Printf("✅ [向量存储工厂] 成功加载向量存储类型: %s", vectorStoreType)

	// 初始化向量数据库和表空间
	if currentVectorStore != nil {
		log.Printf("🔧 [向量存储工厂] 开始初始化向量数据库和表空间...")
		collectionName := getEnv("VECTOR_DB_COLLECTION", cfg.VectorDBCollection)
		if err := currentVectorStore.EnsureCollection(collectionName); err != nil {
			log.Printf("⚠️ [向量存储工厂] 向量集合初始化失败: %v (HTTP模式继续运行)", err)
		} else {
			log.Printf("✅ [向量存储工厂] 向量集合初始化成功")
		}
	} else {
		log.Printf("⚠️ [向量存储工厂] 向量存储不可用，跳过集合初始化")
	}

	// 🔥 【重要】根据USER_REPOSITORY_TYPE创建对应的客户端
	userRepositoryType := getEnv("USER_REPOSITORY_TYPE", cfg.UserRepositoryType)
	log.Printf("🔍 [用户存储仓库] 检测到用户存储类型: %s", userRepositoryType)

	var userRepository models.UserRepository
	var compatibilityVectorService *aliyun.VectorService

	switch userRepositoryType {
	case "vearch":
		log.Printf("🔧 [用户存储仓库] 使用Vearch存储，从工厂获取VearchClient...")
		// 从向量存储工厂获取VearchClient
		vearchClient, err := factory.GetVearchClient()
		if err != nil {
			log.Printf("⚠️ [用户存储仓库] 获取VearchClient失败: %v，使用内存存储", err)
			// 降级到内存存储
			userRepository = store.NewMemoryUserRepository()
		} else {
			log.Printf("✅ [用户存储仓库] 成功获取VearchClient")

			// 创建Vearch用户存储仓库
			userRepository, err = services.CreateUserRepositoryWithAutoDetection(vearchClient)
			if err != nil {
				log.Printf("⚠️ [用户存储仓库] 创建Vearch用户存储仓库失败: %v，使用内存存储", err)
				userRepository = store.NewMemoryUserRepository()
			} else {
				log.Printf("✅ [用户存储仓库] Vearch用户存储仓库创建成功")

				// 为了兼容性，仍然需要创建阿里云VectorService用于API Handler
				embeddingAPIURL := getEnv("EMBEDDING_API_URL", cfg.EmbeddingAPIURL)
				embeddingAPIKey := getEnv("EMBEDDING_API_KEY", cfg.EmbeddingAPIKey)
				vectorDBURL := getEnv("VECTOR_DB_URL", cfg.VectorDBURL)
				vectorDBAPIKey := getEnv("VECTOR_DB_API_KEY", cfg.VectorDBAPIKey)
				vectorDBCollection := getEnv("VECTOR_DB_COLLECTION", cfg.VectorDBCollection)
				vectorDBDimension := getIntEnv("VECTOR_DB_DIMENSION", cfg.VectorDBDimension)
				vectorDBMetric := getEnv("VECTOR_DB_METRIC", cfg.VectorDBMetric)
				similarityThreshold := getFloatEnv("SIMILARITY_THRESHOLD", cfg.SimilarityThreshold)

				compatibilityVectorService = aliyun.NewVectorService(
					embeddingAPIURL,
					embeddingAPIKey,
					vectorDBURL,
					vectorDBAPIKey,
					vectorDBCollection,
					vectorDBDimension,
					vectorDBMetric,
					similarityThreshold,
				)
				log.Printf("✅ [用户存储仓库] 创建阿里云实例用于API兼容性")
			}
		}

	case "aliyun":
		log.Printf("🔧 [用户存储仓库] 使用阿里云存储...")
		// 创建传统阿里云VectorService用于用户存储仓库
		embeddingAPIURL := getEnv("EMBEDDING_API_URL", cfg.EmbeddingAPIURL)
		embeddingAPIKey := getEnv("EMBEDDING_API_KEY", cfg.EmbeddingAPIKey)
		vectorDBURL := getEnv("VECTOR_DB_URL", cfg.VectorDBURL)
		vectorDBAPIKey := getEnv("VECTOR_DB_API_KEY", cfg.VectorDBAPIKey)
		vectorDBCollection := getEnv("VECTOR_DB_COLLECTION", cfg.VectorDBCollection)
		vectorDBDimension := getIntEnv("VECTOR_DB_DIMENSION", cfg.VectorDBDimension)
		vectorDBMetric := getEnv("VECTOR_DB_METRIC", cfg.VectorDBMetric)
		similarityThreshold := getFloatEnv("SIMILARITY_THRESHOLD", cfg.SimilarityThreshold)

		aliyunVectorService := aliyun.NewVectorService(
			embeddingAPIURL,
			embeddingAPIKey,
			vectorDBURL,
			vectorDBAPIKey,
			vectorDBCollection,
			vectorDBDimension,
			vectorDBMetric,
			similarityThreshold,
		)
		log.Printf("✅ [用户存储仓库] 创建阿里云实例用于用户存储")

		// 创建用户存储仓库（使用阿里云实例）
		userRepository, err = services.CreateUserRepositoryWithAutoDetection(aliyunVectorService)
		if err != nil {
			log.Fatalf("❌ [用户存储仓库] 创建阿里云用户存储仓库失败: %v", err)
		}
		log.Printf("✅ [用户存储仓库] 阿里云用户存储仓库创建成功")

		// 兼容性VectorService就是阿里云本身
		compatibilityVectorService = aliyunVectorService

	default:
		log.Printf("🔧 [用户存储仓库] 使用默认存储类型: %s", userRepositoryType)
		// 其他类型（memory, mysql, tencent等）不需要特殊的客户端
		userRepository, err = services.CreateUserRepositoryWithAutoDetection(nil)
		if err != nil {
			log.Fatalf("❌ [用户存储仓库] 创建%s用户存储仓库失败: %v", userRepositoryType, err)
		}
		log.Printf("✅ [用户存储仓库] %s用户存储仓库创建成功", userRepositoryType)

		// 创建阿里云VectorService用于API兼容性（仅在需要时）
		if userRepositoryType == "aliyun" {
			embeddingAPIURL := getEnv("EMBEDDING_API_URL", cfg.EmbeddingAPIURL)
			embeddingAPIKey := getEnv("EMBEDDING_API_KEY", cfg.EmbeddingAPIKey)
			vectorDBURL := getEnv("VECTOR_DB_URL", cfg.VectorDBURL)
			vectorDBAPIKey := getEnv("VECTOR_DB_API_KEY", cfg.VectorDBAPIKey)
			vectorDBCollection := getEnv("VECTOR_DB_COLLECTION", cfg.VectorDBCollection)
			vectorDBDimension := getIntEnv("VECTOR_DB_DIMENSION", cfg.VectorDBDimension)
			vectorDBMetric := getEnv("VECTOR_DB_METRIC", cfg.VectorDBMetric)
			similarityThreshold := getFloatEnv("SIMILARITY_THRESHOLD", cfg.SimilarityThreshold)

			compatibilityVectorService = aliyun.NewVectorService(
				embeddingAPIURL,
				embeddingAPIKey,
				vectorDBURL,
				vectorDBAPIKey,
				vectorDBCollection,
				vectorDBDimension,
				vectorDBMetric,
				similarityThreshold,
			)
			log.Printf("✅ [用户存储仓库] 创建阿里云实例用于API兼容性")
		} else {
			log.Printf("ℹ️ [用户存储仓库] 使用 %s 类型，不创建向量服务", userRepositoryType)
		}
	}

	// 初始化用户存储仓库
	if err := userRepository.InitRepository(); err != nil {
		log.Printf("警告：初始化用户存储仓库失败: %v", err)
	} else {
		log.Println("用户存储仓库初始化成功")
	}

	// 🔥 【重要】修改LLMDrivenContextService以使用新的向量存储工厂
	log.Printf("🔧 [向量存储工厂] 更新LLMDrivenContextService以使用新的向量存储...")
	llmDrivenContextService.GetContextService().SetVectorStore(currentVectorStore)
	log.Printf("✅ [向量存储工厂] LLMDrivenContextService更新完成")

	// 🔥 重要：向量存储设置完成后，重新进行延迟赋值
	log.Printf("🔧 [延迟赋值] 重新设置MultiDimensionalRetriever的向量引擎...")
	llmDrivenContextService.ReinitializeVectorEngine()
	log.Printf("✅ [延迟赋值] 向量引擎重新设置完成")

	// 🔥 初始化安全服务
	log.Println("🔒 [安全服务] 初始化安全服务...")
	securityService, err := initSecurityService()
	if err != nil {
		log.Printf("⚠️ [安全服务] 初始化失败: %v，安全功能将不可用", err)
		securityService = nil
	} else {
		log.Println("✅ [安全服务] 安全服务初始化成功")
	}

	// 创建API处理器（使用兼容性VectorService）
	handler := api.NewHandler(llmDrivenContextService, compatibilityVectorService, userRepository, cfg, securityService)

	// 注册路由并启动服务器
	setupRoutesAndStartServer(router, handler, cfg)
}

// setupRoutesAndStartServer 注册路由并启动服务器
func setupRoutesAndStartServer(router *gin.Engine, handler *api.Handler, cfg *config.Config) {
	// 🔥 静态文件服务（公开访问）
	registerPublicStaticRoutes(router)
	log.Println("✅ 静态文件服务器注册成功")

	// 🔥 健康检查端点（公开访问）
	router.GET("/health", handler.HandleHealth)
	log.Println("✅ 健康检查端点注册成功: /health")

	// 🔥 公开路由组（无需认证）
	public := router.Group("/api")
	{
		// 认证端点
		public.POST("/auth/login", api.LoginHandler)
		public.POST("/role/login", api.RoleLoginHandler)
		public.GET("/role/demo-accounts", api.RoleDemoAccountsHandler)
	}
	log.Println("✅ 公开路由注册成功: /api/auth/login, /api/role/login")

	// 🔥 从环境变量读取速率限制配置
	rateLimitPerMin := getIntEnv("RATE_LIMIT_PER_MIN", 60)
	rateLimitBurst := getIntEnv("RATE_LIMIT_BURST", 100)
	log.Printf("✅ 速率限制配置: %d请求/分钟, 突发%d", rateLimitPerMin, rateLimitBurst)

	// 🔥 受保护路由组（需要JWT认证 + 速率限制）
	protected := router.Group("/api")
	protected.Use(middleware.JWTAuth())
	protected.Use(middleware.RateLimitMiddleware(rateLimitPerMin, rateLimitBurst))
	{
		// 注销：把当前令牌的 jti 写入吊销表，注销后旧令牌立即失效。
		protected.POST("/auth/logout", api.LogoutHandler)

		// Chat路由
		chatGroup := protected.Group("/chat")
		handler.RegisterChatRoutes(chatGroup)

		// 文件路由
		filesGroup := protected.Group("/files")
		handler.RegisterFileRoutes(filesGroup)

		// 健康记录路由
		handler.RegisterHealthRoutes(protected)

		// 护理记录采用独立的轻量写入契约，避免把保存操作误当作聊天检索。
		nursingRecords := protected.Group("/v1/nursing")
		nursingRecords.POST("/records", handler.HandleNursingRecord)

		// Competition Agent endpoint: JWT-protected and limited to the explicit
		// read-only tool allowlist. It cannot persist or mutate nursing data.
		controlledAgent := protected.Group("/v1/agent")
		controlledAgent.POST("/execute", handler.HandleControlledAgent)

		// 安全检测路由
		securityGroup := protected.Group("/security")
		{
			securityGroup.POST("/scan", handler.HandleSecurityScan)
			securityGroup.POST("/detect", handler.HandleSecurityDetect)
			securityGroup.POST("/redact", handler.HandleSecurityRedact)
			securityGroup.GET("/stats", handler.HandleSecurityStats)

			// A versioned, JWT-protected evaluation endpoint. It executes only the
			// pre-generation security pipeline and is reserved for reproducible tests.
			securityEvaluation := protected.Group("/v1/security")
			securityEvaluation.POST("/evaluate-input", handler.HandleSecurityInputEvaluation)
			securityEvaluation.POST("/ablation", handler.HandleSecurityAblationEvaluation)
			securityEvaluation.POST("/threat-ablation", handler.HandleAgentThreatEvaluation)

			experimentEvidence := protected.Group("/v1/experiments")
			experimentEvidence.POST("/threeway/evidence", handler.HandleStructuredThreeWayEvidence)
		}

		// Session管理路由
		protected.GET("/sessions", handler.HandleGetSessionsList)
		protected.GET("/users/:userId/sessions", handler.HandleGetUserSessionDetail)

		// 角色特定路由（仪表盘、告警、推荐等）
		protected.GET("/dashboard", api.GetDashboardHandler)
		protected.GET("/alerts", api.GetAlertsHandler)
		protected.GET("/recommendations", api.GetRecommendationsHandler)
		protected.POST("/call-caregiver", api.CallCaregiverHandler)
		protected.POST("/family-message", api.FamilyMessageHandler)

		// These capabilities are mounted only in the authenticated competition
		// process. No standalone demo listener is part of the runtime path.
		handler.RegisterCompetitionCapabilityRoutes(protected)
		handler.RegisterMemorySecurityRoutes(protected)
		handler.RegisterProjectMemoryRoutes(protected)
		handler.RegisterProjectMemoryMCPRoutes(protected)
		handler.RegisterAgentGatewayRoutes(protected)
		handler.RegisterCompetitionMultimodalRoutes(protected)
		handler.RegisterAuditTraceRoutes(protected)
		protected.GET("/v1/evidence/summary", handler.HandleCompetitionEvidenceSummary)
	}

	log.Println("✅ 受保护路由注册成功: JWT认证 + 速率限制已应用")
	log.Printf("   - Chat路由: /api/chat/*")
	log.Printf("   - 文件路由: /api/files/*")
	log.Printf("   - 安全检测路由: /api/security/*")
	log.Printf("   - Session管理路由: /api/sessions, /api/users/:userId/sessions")
	log.Printf("   - 角色路由: /api/dashboard, /api/alerts, /api/recommendations")
	log.Printf("   - 企业 Agent 治理网关: /api/v1/gateway/status, /api/v1/gateway/chat/completions")

	log.Println("[Routes] Registering causal reasoning and unlearning routes")
	if err := registerAdvancedRoutes(protected, handler, cfg); err != nil {
		log.Printf("[Routes] Advanced routes unavailable: %v", err)
	} else {
		log.Println("[Routes] Advanced routes registered under /api/v1")
	}

	// 🔥 技术监控台路由（用于竞赛演示前端）
	techDashboardHandler := api.NewTechDashboardHandler(handler)
	techDashboardGroup := protected.Group("/v1/tech_dashboard")
	techDashboardHandler.RegisterTechDashboardRoutes(techDashboardGroup)
	log.Println("✅ 技术监控台路由注册成功: /api/v1/tech_dashboard/*")

	// 🔥 WebSocket和管理路由（保持原有逻辑，无认证）
	handler.RegisterWebSocketRoutes(router)
	handler.RegisterManagementRoutes(router)

	// 🔥 MCP工具路由（需要JWT认证）- /api/mcp路径
	mcpGroup := protected.Group("/mcp")
	{
		mcpGroup.POST("/tools/retrieve_context", handler.HandleMCPRetrieveContext)
		mcpGroup.POST("/tools/programming_context", handler.HandleMCPProgrammingContext)
		mcpGroup.POST("/tools/associate_file", handler.HandleMCPAssociateFile)
		mcpGroup.POST("/tools/record_edit", handler.HandleMCPRecordEdit)
		mcpGroup.POST("/tools/local_operation_callback", handler.HandleLocalOperationCallback)
		mcpGroup.POST("/tools/list", handler.HandleMCPToolsList)
		mcpGroup.POST("/tools/call", handler.HandleMCPToolCall)
	}
	log.Println("✅ MCP工具路由注册成功（/api/mcp路径）: JWT认证已应用")

	// 🔥 根级别MCP工具路由（需要JWT认证）- /mcp路径（实验脚本使用）
	rootMcpGroup := router.Group("/mcp")
	rootMcpGroup.Use(middleware.JWTAuth())
	rootMcpGroup.Use(middleware.RateLimitMiddleware(rateLimitPerMin, rateLimitBurst))
	{
		rootMcpGroup.POST("/tools/create_context", handler.HandleStoreContext)
		rootMcpGroup.POST("/tools/read_context", handler.HandleRetrieveContext)
		rootMcpGroup.POST("/tools/retrieve_context", handler.HandleMCPRetrieveContext)
	}
	log.Println("✅ 根级别MCP工具路由注册成功（/mcp路径）: JWT认证已应用")

	// 🔥 批量embedding路由
	// 即使服务未配置也要注册：路由存在性、鉴权与 503 语义都要保持一致，
	// 否则调用方拿到 404 会误判为路径错误，也看不到"能力未开启"。
	batchHandler := handler.GetBatchEmbeddingHandler()
	if batchHandler == nil {
		batchHandler = api.NewBatchEmbeddingHandler(nil)
		log.Println("⚠️ 批量Embedding服务未初始化，注册为 503 占位路由")
	} else {
		log.Println("✅ 批量Embedding路由注册成功")
	}
	batchHandler.RegisterBatchEmbeddingRoutes(router)

	// 创建并注册Streamable HTTP处理器 - 这是HTTP模式的主要协议
	streamableHandler := api.NewStreamableHTTPHandler(handler)
	streamableHandler.RegisterStreamableHTTPRoutes(router)

	// 获取端口配置 - 优先使用HTTP_SERVER_PORT，兼容PORT
	port := getEnv("HTTP_SERVER_PORT", getEnv("PORT", cfg.HTTPServerPort))
	host := getEnv("HOST", cfg.Host)
	addr := fmt.Sprintf("%s:%s", host, port)

	// 创建HTTP服务器
	srv := &http.Server{
		Addr:         addr,
		Handler:      router,
		ReadTimeout:  2 * time.Minute, // 增加到2分钟，支持长时间LLM调用
		WriteTimeout: 2 * time.Minute, // 增加到2分钟，支持长时间响应
		IdleTimeout:  5 * time.Minute, // 增加空闲超时
	}

	// 优雅关闭处理
	go func() {
		sigint := make(chan os.Signal, 1)
		signal.Notify(sigint, os.Interrupt, syscall.SIGTERM)
		<-sigint

		log.Println("正在关闭服务器...")

		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
		defer cancel()

		if err := srv.Shutdown(ctx); err != nil {
			log.Printf("服务器关闭时出错: %v", err)
		}
		handler.StopCompetitionCapabilities()
		log.Println("服务器已关闭")
	}()

	// 启动HTTP服务器
	log.Printf("Context-Keeper Streamable HTTP MCP 服务器启动在 %s", addr)
	log.Printf("服务信息: http://%s/", addr)
	log.Printf("健康检查: http://%s/health", addr)
	log.Printf("MCP协议端点: http://%s/mcp", addr)
	log.Printf("能力查询端点: http://%s/mcp/capabilities", addr)

	if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatalf("HTTP服务器启动失败: %v", err)
	}
}

// registerPublicStaticRoutes deliberately exposes only the UI. Runtime files
// under data/temp may contain uploads or generated reports and must not be a
// public download surface.
func registerPublicStaticRoutes(router *gin.Engine) {
	router.Static("/web", "./web")
	router.StaticFile("/", "./web/index.html") // D16 默认首页：项目记忆三入口与三幕演示主入口（旧首页保留于 index_legacy.html）
	// 兼容 /tech_dashboard.html 这类根路径入口（README 与启动脚本中的地址）：
	// 只有 web/ 下确实存在的静态文件才会被返回，其余仍未注册路径继续 404。
	router.NoRoute(serveWebStaticFallback)
}

// serveWebStaticFallback 在不改变既有路由的前提下，把未命中的 GET/HEAD 请求
// 当作 ./web 下的静态文件处理，并做路径穿越校验。
func serveWebStaticFallback(c *gin.Context) {
	if c.Request.Method != http.MethodGet && c.Request.Method != http.MethodHead {
		c.JSON(http.StatusNotFound, gin.H{"error": "not found"})
		return
	}

	cleanPath := path.Clean("/" + c.Request.URL.Path)
	root, rootErr := filepath.Abs("./web")
	target, targetErr := filepath.Abs(filepath.Join(root, filepath.FromSlash(cleanPath)))
	// 仅允许 web/ 目录内的普通文件，拒绝 ../ 穿越与目录列举。
	if rootErr != nil || targetErr != nil || !strings.HasPrefix(target, root+string(os.PathSeparator)) {
		c.JSON(http.StatusNotFound, gin.H{"error": "not found"})
		return
	}
	info, statErr := os.Stat(target)
	if statErr != nil || info.IsDir() {
		c.JSON(http.StatusNotFound, gin.H{"error": "not found"})
		return
	}
	c.File(target)
}

// initSecurityService 初始化安全服务
func initSecurityService() (*security.SecurityService, error) {
	// 配置文件路径
	configPath := getEnv("SECURITY_CONFIG_PATH", "./config/security_policy.yaml")
	auditLogPath := getEnv("SECURITY_AUDIT_LOG_PATH", "./data/security_audit.log")

	// 创建安全服务
	securityService, err := security.NewSecurityService(configPath, auditLogPath)
	if err != nil {
		return nil, fmt.Errorf("创建安全服务失败: %w", err)
	}

	log.Printf("✅ [安全服务] 安全服务初始化成功")
	log.Printf("   - 配置文件: %s", configPath)
	log.Printf("   - 审计日志: %s", auditLogPath)

	return securityService, nil
}

// registerAdvancedRoutes 注册高级路由（因果推理、机器遗忘）
func registerAdvancedRoutes(router *gin.RouterGroup, handler *api.Handler, cfg *config.Config) error {
	// 创建v1路由组
	v1 := router.Group("/v1")

	// 1. 初始化因果推理Handler所需依赖
	log.Println("🔧 [因果推理] 初始化因果推理Handler依赖...")

	// 获取LLM客户端
	llmClient, err := initOllamaClient(cfg)
	if err != nil {
		log.Printf("⚠️ [因果推理] Ollama客户端初始化失败: %v", err)
		return fmt.Errorf("Ollama客户端初始化失败: %w", err)
	}
	log.Println("✅ [因果推理] Ollama客户端初始化成功")

	// 获取Neo4j引擎
	kgEngine, err := initNeo4jEngine(cfg)
	if err != nil {
		// PCCM extraction is analysis-only and must remain available even when
		// the optional graph store is unavailable. Persistence is disabled by
		// the handler, while graph-dependent inference remains unavailable.
		log.Printf("⚠️ [因果推理] Neo4j引擎不可用，启用仅分析模式: %v", err)
		kgEngine = nil
	} else {
		log.Println("✅ [因果推理] Neo4j引擎初始化成功")
	}

	// 创建因果推理Handler
	ollamaClient, ok := llmClient.(*llm.OllamaLocalClient)
	if !ok {
		return fmt.Errorf("LLM客户端类型不匹配，需要OllamaLocalClient")
	}
	causalHandler := api.NewCausalReasoningHandler(ollamaClient, kgEngine, handler.GetSecurityService())
	api.RegisterCausalReasoningRoutes(v1, causalHandler)
	log.Println("✅ [因果推理] 路由注册成功")

	// 2. 初始化机器遗忘Handler所需依赖
	log.Println("🔧 [机器遗忘] 初始化机器遗忘Handler依赖...")

	// 获取向量存储
	vectorStore, err := initVectorStore(cfg)
	if err != nil {
		log.Printf("⚠️ [机器遗忘] 向量存储初始化失败: %v", err)
		return fmt.Errorf("向量存储初始化失败: %w", err)
	}
	log.Println("✅ [机器遗忘] 向量存储初始化成功")

	// 创建机器遗忘服务配置
	unlearningConfig := &models.UnlearningConfig{
		Enabled:                     true,
		DefaultEpsilon:              1.0,
		DefaultLearningRate:         0.001,
		DefaultMaxIterations:        50,
		DefaultConvergenceThreshold: 1e-6,
		DefaultRetainedSampleRatio:  100,
		MaxPrivacyBudgetPerUser:     10.0,
	}

	// 创建差分隐私服务
	dpService := security.NewDifferentialPrivacy(1.0, 1e-5)

	unlearningService := services.NewMachineUnlearningService(vectorStore, dpService, unlearningConfig)
	log.Println("✅ [机器遗忘] 机器遗忘服务创建成功")

	// 创建机器遗忘Handler
	unlearningHandler := api.NewUnlearningHandler(unlearningService, true)
	api.RegisterUnlearningRoutes(v1, unlearningHandler)
	log.Println("✅ [机器遗忘] 路由注册成功")
	modelUnlearningHandler := api.NewModelUnlearningResearchHandler()
	api.RegisterModelUnlearningRoutes(v1, modelUnlearningHandler)
	log.Println("✅ [模型遗忘研究] 路由注册成功（默认关闭）")

	// 3. 注册多模态隐私处理路由
	log.Println("🔧 [多模态] 注册多模态隐私处理路由...")
	handler.RegisterCompetitionMultimodalRoutes(v1)
	log.Println("✅ [多模态] 路由注册成功: /api/v1/multimodal/image/deidentify, /api/v1/multimodal/audio/*")

	return nil
}

// initOllamaClient 初始化Ollama LLM客户端
func initOllamaClient(cfg *config.Config) (llm.LLMClient, error) {
	ollamaHost := getEnv("OLLAMA_HOST", "http://localhost:11434")
	ollamaModel := getEnv("OLLAMA_MODEL", "qwen2.5:3b") // 默认值与 docker-compose.yml 一致

	llmConfig := &llm.LLMConfig{
		Provider: "ollama_local",
		Model:    ollamaModel,
		BaseURL:  ollamaHost,
		Timeout:  30 * time.Second,
		Extra: map[string]interface{}{
			"max_tokens":  2000,
			"temperature": 0.7,
		},
	}

	client, err := llm.NewOllamaLocalClient(llmConfig)
	if err != nil {
		return nil, fmt.Errorf("Ollama客户端创建失败: %w", err)
	}

	log.Printf("✅ Ollama客户端配置: Host=%s, Model=%s", ollamaHost, ollamaModel)
	return client, nil
}

// initNeo4jEngine 初始化Neo4j知识图谱引擎
func initNeo4jEngine(cfg *config.Config) (*knowledge.Neo4jEngine, error) {
	knowledgeConfig := neo4jEngineConfigFromEnv()

	engine, err := knowledge.NewNeo4jEngine(knowledgeConfig)
	if err != nil {
		return nil, fmt.Errorf("Neo4j引擎创建失败: %w", err)
	}

	log.Printf("✅ Neo4j引擎配置: URI=%s, Username=%s", knowledgeConfig.URI, knowledgeConfig.Username)
	return engine, nil
}

func neo4jEngineConfigFromEnv() *knowledge.Neo4jConfig {
	return &knowledge.Neo4jConfig{
		URI:                     getEnv("NEO4J_URI", "bolt://localhost:7687"),
		Username:                getEnv("NEO4J_USERNAME", "neo4j"),
		Password:                getEnv("NEO4J_PASSWORD", "neo4j_password"),
		Database:                getEnv("NEO4J_DATABASE", "neo4j"),
		MaxConnectionPoolSize:   getIntEnv("NEO4J_MAX_CONNECTION_POOL_SIZE", 50),
		ConnectionTimeout:       getDurationEnv("NEO4J_CONNECTION_TIMEOUT", 30*time.Second),
		MaxTransactionRetryTime: getDurationEnv("NEO4J_MAX_TRANSACTION_RETRY_TIME", 15*time.Second),
	}
}

func getDurationEnv(key string, defaultValue time.Duration) time.Duration {
	value := getEnv(key, "")
	if parsed, err := time.ParseDuration(value); err == nil && parsed > 0 {
		return parsed
	}
	return defaultValue
}

// initVectorStore 初始化向量存储
func initVectorStore(cfg *config.Config) (models.VectorStore, error) {
	vectorStoreType := getEnv("VECTOR_STORE_TYPE", cfg.VectorStoreType)

	log.Printf("🔍 [向量存储] 检测到向量存储类型: %s", vectorStoreType)

	// 使用向量存储工厂
	factory, err := vectorstore.InitializeFactoryFromEnv()
	if err != nil {
		return nil, fmt.Errorf("向量存储工厂初始化失败: %w", err)
	}

	currentVectorStore, err := factory.GetCurrentVectorStore()
	if err != nil {
		return nil, fmt.Errorf("获取当前向量存储失败: %w", err)
	}

	if currentVectorStore == nil {
		return nil, fmt.Errorf("向量存储不可用")
	}

	// 确保集合存在
	collectionName := getEnv("VECTOR_DB_COLLECTION", cfg.VectorDBCollection)
	if err := currentVectorStore.EnsureCollection(collectionName); err != nil {
		log.Printf("⚠️ [向量存储] 集合初始化警告: %v", err)
	}

	log.Printf("✅ 向量存储配置: Type=%s, Collection=%s", vectorStoreType, collectionName)
	return currentVectorStore, nil
}
