# BM25索引重启恢复实现指南

## 概述

BM25索引是进程内存储，服务器重启后会丢失。本文档提供两种恢复策略。

## 方案对比

### 方案1：启动时从数据库全量重建（推荐用于生产）

**优点**：
- 重启后立即可用，无需等待新写入
- 适合文档量不大的场景（<100万文档）

**缺点**：
- 启动时间增加
- 需要完整扫描向量数据库

**实现复杂度**：中等

### 方案2：惰性重建（已实现 - 当前方案）

**优点**：
- 启动快速
- 实现简单
- 随着新写入自动恢复

**缺点**：
- 重启后索引为空，直到有新写入
- 历史数据在重建前不可搜索

**实现状态**：✅ 已完成
- 通过修改`storeMemory()`实现，每次写入自动更新BM25索引

## 方案1实现：启动时全量重建

### 1. 在`cmd/server/main.go`中添加重建逻辑

\`\`\`go
// 在创建bm25Index后添加
bm25Index := bm25.NewIndex()
storageEngines["bm25_index"] = bm25Index

// 🔥 重启恢复：从数据库重建BM25索引
if err := rebuildBM25IndexFromDatabase(bm25Index, originalContextService); err != nil {
    logger.Warnf("⚠️ [BM25恢复] BM25索引重建失败，将从新写入开始构建: %v", err)
} else {
    logger.Infof("✅ [BM25恢复] BM25索引重建完成")
}
\`\`\`

### 2. 实现重建函数

在`cmd/server/main.go`中添加：

\`\`\`go
// rebuildBM25IndexFromDatabase 从数据库重建BM25索引
// 这是启动时的一次性操作，用于恢复重启前的索引状态
func rebuildBM25IndexFromDatabase(bm25Index *bm25.Index, contextService *services.ContextService) error {
    ctx := context.Background()
    
    // 获取向量存储接口
    vectorStore := contextService.GetVectorStore()
    if vectorStore == nil {
        return fmt.Errorf("向量存储未初始化")
    }
    
    // 分页扫描所有文档
    pageSize := 1000
    offset := 0
    totalDocs := 0
    
    log.Printf("🔄 [BM25恢复] 开始从数据库重建BM25索引...")
    
    for {
        // 使用SearchMemories获取文档（需要添加ScanAll方法）
        // 这里简化处理，实际需要根据向量服务的API调整
        memories, err := scanMemoriesPage(ctx, vectorStore, offset, pageSize)
        if err != nil {
            return fmt.Errorf("扫描文档失败: %w", err)
        }
        
        if len(memories) == 0 {
            break // 没有更多文档
        }
        
        // 批量添加到BM25索引
        for _, memory := range memories {
            doc := bm25.Document{
                DocID:       memory.ID,
                UserID:      memory.UserID,
                TenantID:    memory.UserID,
                WorkspaceID: extractWorkspaceID(memory.Metadata),
                SessionID:   memory.SessionID,
                Title:       extractTitle(memory.Metadata),
                Content:     memory.Content,
                Fields:      extractFields(memory.Metadata),
            }
            bm25Index.Add(doc)
            totalDocs++
        }
        
        offset += pageSize
        
        if offset%10000 == 0 {
            log.Printf("🔄 [BM25恢复] 已重建 %d 个文档...", offset)
        }
    }
    
    log.Printf("✅ [BM25恢复] 索引重建完成，共 %d 个文档", totalDocs)
    return nil
}

// scanMemoriesPage 分页扫描记忆（需要根据实际向量服务API调整）
func scanMemoriesPage(ctx context.Context, vectorStore models.VectorStore, offset, limit int) ([]*models.Memory, error) {
    // 这里需要实现实际的分页扫描逻辑
    // 如果向量服务不支持扫描，可以考虑：
    // 1. 添加专门的扫描API
    // 2. 使用数据库直接查询
    // 3. 维护一个文档ID列表文件
    return nil, fmt.Errorf("未实现：需要根据向量服务API实现")
}
\`\`\`

### 3. 向量服务添加扫描支持

如果向量服务是阿里云向量数据库，需要添加扫描API：

在`pkg/aliyun/vector_service.go`中：

\`\`\`go
// ScanMemories 分页扫描所有记忆（用于BM25索引恢复）
func (vs *VectorService) ScanMemories(ctx context.Context, offset, limit int) ([]*models.Memory, error) {
    // 使用阿里云向量数据库的Query API
    // filter: 无过滤条件，获取所有文档
    // pagination: offset + limit
    
    // 实现细节取决于阿里云向量数据库的API
    return nil, fmt.Errorf("未实现")
}
\`\`\`

## 方案2实现：惰性重建（当前实现）

### 已完成的修改

1. **`ContextService`添加BM25索引引用**
   - 文件：`internal/services/context_service.go`
   - 添加：`bm25IndexRef`, `bm25Mutex`, `SetBM25Index()`, `GetBM25Index()`

2. **`storeMemory()`同步更新BM25**
   - 文件：`internal/services/context_service.go`
   - 在存储向量后立即更新BM25索引

3. **`LLMDrivenContextService`初始化时设置BM25**
   - 文件：`internal/services/llm_driven_context_service.go`
   - 在`NewLLMDrivenContextServiceWithEngines()`中设置BM25索引引用

### 工作流程

1. 服务器启动 → BM25索引为空
2. 用户添加文档 → 同时写入向量DB和BM25索引
3. 随着写入增加，BM25索引逐渐恢复
4. 新文档立即可用于BM25检索

### 监控指标

建议添加Prometheus指标：

\`\`\`go
// BM25索引大小
bm25_index_document_count{tenant_id="xxx"} 1234

// BM25索引恢复进度（如果实现方案1）
bm25_index_rebuild_progress{status="running|completed|failed"} 0.75
\`\`\`

## 测试验证

### 1. 测试惰性恢复（当前方案）

\`\`\`bash
# 1. 启动服务器
./context-keeper

# 2. 添加文档
curl -X POST http://localhost:8088/api/v1/context/add \\
  -H "Authorization: Bearer TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"user_id": "test", "content": "测试BM25索引"}'

# 3. 检查日志，应该看到：
# ✅ [BM25索引] 文档已同步到BM25索引: doc_id=xxx, user_id=test

# 4. 执行检索
curl -X POST http://localhost:8088/api/v1/context/retrieve \\
  -H "Authorization: Bearer TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"user_id": "test", "query": "测试BM25"}'

# 5. 验证返回的fusion_mode不是vector_only_fallback
\`\`\`

### 2. 测试重启恢复（如果实现方案1）

\`\`\`bash
# 1. 添加多个文档
for i in {1..100}; do
  curl -X POST http://localhost:8088/api/v1/context/add \\
    -H "Authorization: Bearer TOKEN" \\
    -H "Content-Type: application/json" \\
    -d "{\"user_id\": \"test\", \"content\": \"文档$i 包含关键词\"}"
done

# 2. 重启服务器
kill $(pgrep context-keeper)
./context-keeper

# 3. 检查启动日志
# 应该看到：✅ [BM25恢复] 索引重建完成，共 100 个文档

# 4. 立即执行检索，验证BM25可用
curl -X POST http://localhost:8088/api/v1/context/retrieve \\
  -H "Authorization: Bearer TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"user_id": "test", "query": "关键词"}'
\`\`\`

## 推荐方案

**生产环境**：实现方案1（启动时全量重建）
- 如果文档量<10万：全量重建
- 如果文档量>10万：可选方案1或方案2，根据启动时间要求决定

**开发/测试环境**：方案2（惰性重建）已足够
- 当前已实现
- 启动快速
- 适合频繁重启的开发场景

## 后续优化

1. **增量重建**：只重建最近N天的文档
2. **持久化快照**：定期将BM25索引序列化到磁盘
3. **后台异步重建**：启动后在后台线程重建，不阻塞服务
4. **重建进度API**：提供HTTP端点查询重建进度

## 相关文件

- `internal/engines/bm25/index.go` - BM25索引实现
- `internal/services/context_service.go` - 文档存储和BM25更新
- `cmd/server/main.go` - 服务器启动和索引初始化
