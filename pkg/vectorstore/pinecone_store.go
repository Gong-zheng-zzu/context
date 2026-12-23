package vectorstore

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/models"
)

// PineconeVectorStore Pinecone向量存储实现
//
// 说明：
//   - Pinecone 是纯向量数据库，不提供 embedding 能力，因此向量化由配置的
//     EmbeddingConfig.APIEndpoint 完成（与 Qdrant 实现保持一致，Ollama 兼容格式）。
//   - Pinecone 的 "collection" 概念映射为 "namespace"（命名空间），通过命名空间
//     实现多集合隔离。
//   - 集合/命名空间在 Pinecone 中首次写入时自动创建，无需显式建集合。
type PineconeVectorStore struct {
	config          *models.VectorStoreConfig
	httpClient      *http.Client
	baseURL         string // Pinecone index host，如 https://index-project.svc.region.pinecone.io
	apiKey          string
	namespace       string // 默认命名空间（映射 collection）
	embeddingURL    string
	embeddingModel  string
	embeddingAPIKey string
	dimension       int
}

// pineconeUpsertVector Pinecone upsert 的单个向量条目
type pineconeUpsertVector struct {
	ID       string                 `json:"id"`
	Values   []float32              `json:"values"`
	Metadata map[string]interface{} `json:"metadata,omitempty"`
}

// NewPineconeVectorStore 创建Pinecone向量存储实例
func NewPineconeVectorStore(config *models.VectorStoreConfig) (*PineconeVectorStore, error) {
	baseURL := strings.TrimRight(config.DatabaseConfig.Endpoint, "/")
	if baseURL == "" {
		return nil, fmt.Errorf("Pinecone endpoint is required")
	}

	namespace := os.Getenv("VECTOR_DB_COLLECTION")
	if namespace == "" {
		namespace = config.DefaultCollection
	}
	if namespace == "" {
		namespace = config.DatabaseConfig.Collection
	}

	store := &PineconeVectorStore{
		config:          config,
		baseURL:         baseURL,
		apiKey:          config.DatabaseConfig.APIKey,
		namespace:       namespace,
		embeddingURL:    config.EmbeddingConfig.APIEndpoint,
		embeddingModel:  config.EmbeddingConfig.Model,
		embeddingAPIKey: config.EmbeddingConfig.APIKey,
		dimension:       config.EmbeddingConfig.Dimension,
		httpClient: &http.Client{
			Timeout: 30 * time.Second,
		},
	}

	log.Printf("[Pinecone向量存储] 初始化: host=%s, namespace=%q, dimension=%d",
		store.baseURL, store.namespace, store.dimension)

	// 校验 index 是否可达
	if err := store.EnsureCollection(store.namespace); err != nil {
		return nil, fmt.Errorf("初始化Pinecone存储失败: %w", err)
	}

	log.Printf("[Pinecone向量存储] ✅ 初始化完成")
	return store, nil
}

// doJSON 发送JSON请求并解析响应
func (p *PineconeVectorStore) doJSON(ctx context.Context, method, path string, query url.Values, body interface{}, out interface{}) error {
	var buf bytes.Buffer
	if body != nil {
		encoder := json.NewEncoder(&buf)
		encoder.SetEscapeHTML(false)
		if err := encoder.Encode(body); err != nil {
			return err
		}
	}

	fullURL := p.baseURL + path
	if len(query) > 0 {
		fullURL += "?" + query.Encode()
	}

	req, err := http.NewRequestWithContext(ctx, method, fullURL, &buf)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json; charset=utf-8")
	req.Header.Set("Api-Key", p.apiKey)

	resp, err := p.httpClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		respBody, _ := io.ReadAll(resp.Body)
		return fmt.Errorf("Pinecone API返回错误 (status=%d): %s", resp.StatusCode, string(respBody))
	}

	if out != nil {
		if err := json.NewDecoder(resp.Body).Decode(out); err != nil {
			return err
		}
	}
	return nil
}

// resolveNamespace 解析命名空间：优先使用传入名称，回退到默认命名空间
func (p *PineconeVectorStore) resolveNamespace(name string) string {
	if name != "" {
		return name
	}
	return p.namespace
}

// GenerateEmbedding 生成文本嵌入向量（Ollama 兼容格式）
func (p *PineconeVectorStore) GenerateEmbedding(text string) ([]float32, error) {
	return p.generateEmbeddingContext(context.Background(), text)
}

func (p *PineconeVectorStore) generateEmbeddingContext(ctx context.Context, text string) ([]float32, error) {
	if p.embeddingURL == "" {
		return nil, fmt.Errorf("Pinecone embedding endpoint is not configured")
	}

	payload := map[string]interface{}{
		"model":  p.embeddingModel,
		"prompt": text,
	}

	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(payload); err != nil {
		return nil, err
	}

	req, err := http.NewRequestWithContext(ctx, "POST", p.embeddingURL, &buf)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json; charset=utf-8")
	if p.embeddingAPIKey != "" {
		req.Header.Set("Authorization", "Bearer "+p.embeddingAPIKey)
	}

	resp, err := p.httpClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("调用embedding API失败: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != 200 {
		respBody, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("embedding API返回错误: %s", string(respBody))
	}

	var result struct {
		Embedding []float32 `json:"embedding"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, err
	}
	if len(result.Embedding) == 0 {
		return nil, fmt.Errorf("embedding API返回空向量")
	}
	return result.Embedding, nil
}

// GetEmbeddingDimension 获取向量维度
func (p *PineconeVectorStore) GetEmbeddingDimension() int {
	if p.dimension > 0 {
		return p.dimension
	}
	return p.config.EmbeddingConfig.Dimension
}

// StoreMemory 存储记忆
func (p *PineconeVectorStore) StoreMemory(memory *models.Memory) error {
	if memory == nil {
		return fmt.Errorf("memory is required")
	}
	if strings.TrimSpace(memory.UserID) == "" || strings.TrimSpace(memory.SessionID) == "" {
		return fmt.Errorf("memory user_id and session_id are required")
	}

	vector, err := p.GenerateEmbedding(memory.Content)
	if err != nil {
		return fmt.Errorf("生成嵌入向量失败: %w", err)
	}

	metadata := make(map[string]interface{}, len(memory.Metadata)+4)
	for k, v := range memory.Metadata {
		metadata[k] = v
	}
	metadata["content"] = memory.Content
	metadata["session_id"] = memory.SessionID
	metadata["user_id"] = memory.UserID
	metadata["timestamp"] = memory.Timestamp

	return p.upsert(p.namespace, []pineconeUpsertVector{{
		ID:       memory.ID,
		Values:   vector,
		Metadata: metadata,
	}})
}

// StoreMessage 存储消息
func (p *PineconeVectorStore) StoreMessage(message *models.Message) error {
	if message == nil {
		return fmt.Errorf("message is required")
	}
	if strings.TrimSpace(message.UserID) == "" || strings.TrimSpace(message.SessionID) == "" {
		return fmt.Errorf("message user_id and session_id are required")
	}

	vector, err := p.GenerateEmbedding(message.Content)
	if err != nil {
		return fmt.Errorf("生成嵌入向量失败: %w", err)
	}

	metadata := make(map[string]interface{}, len(message.Metadata)+5)
	for k, v := range message.Metadata {
		metadata[k] = v
	}
	metadata["content"] = message.Content
	metadata["session_id"] = message.SessionID
	metadata["user_id"] = message.UserID
	metadata["role"] = message.Role
	metadata["timestamp"] = message.Timestamp

	return p.upsert(p.namespace, []pineconeUpsertVector{{
		ID:       message.ID,
		Values:   vector,
		Metadata: metadata,
	}})
}

// upsert 写入向量（Pinecone upsert 按 ID 幂等覆盖）
func (p *PineconeVectorStore) upsert(namespace string, vectors []pineconeUpsertVector) error {
	body := map[string]interface{}{
		"vectors":   vectors,
		"namespace": p.resolveNamespace(namespace),
	}

	var result struct {
		UpsertedCount int `json:"upsertedCount"`
	}
	if err := p.doJSON(context.Background(), "POST", "/vectors/upsert", nil, body, &result); err != nil {
		return err
	}
	log.Printf("[Pinecone向量存储] ✅ 成功写入 %d 个向量 (namespace=%q)", result.UpsertedCount, p.resolveNamespace(namespace))
	return nil
}

// StoreEnhancedMemory 存储增强记忆
func (p *PineconeVectorStore) StoreEnhancedMemory(memory *models.EnhancedMemory) error {
	return p.StoreMemory(memory.Memory)
}

// StoreEnhancedMessage 存储增强消息
func (p *PineconeVectorStore) StoreEnhancedMessage(message *models.EnhancedMessage) error {
	return p.StoreMessage(message.Message)
}

// CountMemories 统计指定会话的记忆数量
func (p *PineconeVectorStore) CountMemories(sessionID string) (int, error) {
	return p.countByFilter(p.namespace, map[string]interface{}{
		"session_id": map[string]interface{}{"$eq": sessionID},
	})
}

// countByFilter 通过 describe_index_stats 统计满足 filter 的向量数量
func (p *PineconeVectorStore) countByFilter(namespace string, filter map[string]interface{}) (int, error) {
	body := map[string]interface{}{
		"filter": filter,
	}
	var result struct {
		TotalVectorCount int `json:"totalVectorCount"`
	}
	if err := p.doJSON(context.Background(), "POST", "/describe_index_stats", nil, body, &result); err != nil {
		return 0, err
	}
	return result.TotalVectorCount, nil
}

// SearchByVector 向量搜索
func (p *PineconeVectorStore) SearchByVector(ctx context.Context, vector []float32, options *models.SearchOptions) ([]models.SearchResult, error) {
	if options == nil {
		return nil, fmt.Errorf("search options are required")
	}

	filter := buildPineconeFilter(options)
	limit := options.Limit
	if limit <= 0 {
		limit = 10
	}

	return p.query(ctx, vector, limit, p.namespace, filter)
}

// SearchByText 文本搜索
func (p *PineconeVectorStore) SearchByText(ctx context.Context, query string, options *models.SearchOptions) ([]models.SearchResult, error) {
	vector, err := p.generateEmbeddingContext(ctx, query)
	if err != nil {
		return nil, err
	}
	return p.SearchByVector(ctx, vector, options)
}

// SearchByID 根据ID精确搜索（Pinecone fetch by id）
func (p *PineconeVectorStore) SearchByID(ctx context.Context, id string, options *models.SearchOptions) ([]models.SearchResult, error) {
	if strings.TrimSpace(id) == "" {
		return nil, fmt.Errorf("id is required")
	}
	record, err := p.fetchByID(ctx, p.namespace, id)
	if err != nil {
		return nil, err
	}
	if record == nil {
		return nil, nil
	}
	return []models.SearchResult{{
		ID:     record.ID,
		Score:  1.0, // fetch 无相似度语义，命中即返回 1.0
		Fields: record.Metadata,
	}}, nil
}

// SearchByFilter 根据过滤条件搜索（无向量时使用零向量 + 元数据过滤兜底）
func (p *PineconeVectorStore) SearchByFilter(ctx context.Context, filter string, options *models.SearchOptions) ([]models.SearchResult, error) {
	if options == nil {
		options = &models.SearchOptions{Limit: 10}
	}
	if options.Limit <= 0 {
		options.Limit = 10
	}

	metadataFilter := parsePineconeFilter(filter)
	if len(metadataFilter) == 0 {
		return nil, fmt.Errorf("无法解析过滤条件: %s", filter)
	}

	// Pinecone 的 query 必须携带向量；纯元数据过滤时使用零向量近似。
	dim := p.GetEmbeddingDimension()
	if dim <= 0 {
		return nil, fmt.Errorf("Pinecone dimension is not configured")
	}
	dummy := make([]float32, dim)

	return p.query(ctx, dummy, options.Limit, p.namespace, metadataFilter)
}

// query 执行 Pinecone 向量查询
func (p *PineconeVectorStore) query(ctx context.Context, vector []float32, topK int, namespace string, filter map[string]interface{}) ([]models.SearchResult, error) {
	body := map[string]interface{}{
		"vector":          vector,
		"topK":            topK,
		"includeMetadata": true,
		"includeValues":   false,
	}
	if len(filter) > 0 {
		body["filter"] = filter
	}
	if ns := p.resolveNamespace(namespace); ns != "" {
		body["namespace"] = ns
	}

	var result struct {
		Matches []struct {
			ID       string                 `json:"id"`
			Score    float64                `json:"score"`
			Metadata map[string]interface{} `json:"metadata"`
		} `json:"matches"`
	}
	if err := p.doJSON(ctx, "POST", "/query", nil, body, &result); err != nil {
		return nil, err
	}

	results := make([]models.SearchResult, 0, len(result.Matches))
	for _, m := range result.Matches {
		results = append(results, models.SearchResult{
			ID:     m.ID,
			Score:  m.Score,
			Fields: m.Metadata,
		})
	}
	log.Printf("[Pinecone向量存储] ✅ 查询完成，返回 %d 个结果", len(results))
	return results, nil
}

// fetchByID 按 ID 获取单个向量
func (p *PineconeVectorStore) fetchByID(ctx context.Context, namespace, id string) (*models.VectorRecord, error) {
	query := url.Values{}
	query.Set("ids", id)
	if ns := p.resolveNamespace(namespace); ns != "" {
		query.Set("namespace", ns)
	}

	var result struct {
		Vectors map[string]struct {
			ID       string                 `json:"id"`
			Values   []float32              `json:"values"`
			Metadata map[string]interface{} `json:"metadata"`
		} `json:"vectors"`
	}
	if err := p.doJSON(ctx, "GET", "/vectors/fetch", query, nil, &result); err != nil {
		return nil, err
	}

	v, ok := result.Vectors[id]
	if !ok {
		return nil, nil
	}
	return &models.VectorRecord{
		ID:             v.ID,
		CollectionName: p.resolveNamespace(namespace),
		Vector:         v.Values,
		Metadata:       v.Metadata,
	}, nil
}

// EnsureCollection 确保命名空间可用（校验 index 可达）
func (p *PineconeVectorStore) EnsureCollection(collectionName string) error {
	var result struct {
		Dimension int `json:"dimension"`
	}
	// describe_index_stats 不带 filter 时返回 index 概览，可校验可达性
	if err := p.doJSON(context.Background(), "POST", "/describe_index_stats", nil, map[string]interface{}{}, &result); err != nil {
		return fmt.Errorf("Pinecone index 不可达: %w", err)
	}
	log.Printf("[Pinecone向量存储] index 可达，维度=%d", result.Dimension)
	return nil
}

// CreateCollection Pinecone 命名空间首次写入自动创建，无需显式建集合
func (p *PineconeVectorStore) CreateCollection(name string, config *models.CollectionConfig) error {
	log.Printf("[Pinecone向量存储] 命名空间将在首次写入时自动创建: %q", name)
	return nil
}

// DeleteCollection 删除命名空间下的所有向量
func (p *PineconeVectorStore) DeleteCollection(name string) error {
	ns := p.resolveNamespace(name)
	body := map[string]interface{}{
		"deleteAll": true,
	}
	if ns != "" {
		body["namespace"] = ns
	}
	if err := p.doJSON(context.Background(), "POST", "/vectors/delete", nil, body, nil); err != nil {
		return err
	}
	log.Printf("[Pinecone向量存储] ✅ 已删除命名空间 %q 下所有向量", ns)
	return nil
}

// CollectionExists 检查命名空间是否存在（是否已有向量）
func (p *PineconeVectorStore) CollectionExists(name string) (bool, error) {
	var result struct {
		Namespaces map[string]struct {
			VectorCount int `json:"vectorCount"`
		} `json:"namespaces"`
		TotalVectorCount int `json:"totalVectorCount"`
	}
	if err := p.doJSON(context.Background(), "POST", "/describe_index_stats", nil, map[string]interface{}{}, &result); err != nil {
		return false, err
	}
	ns := p.resolveNamespace(name)
	if ns == "" {
		return result.TotalVectorCount > 0, nil
	}
	_, exists := result.Namespaces[ns]
	return exists, nil
}

// StoreUserInfo 存储用户信息（以确定性 ID 写入，元数据承载用户信息）
func (p *PineconeVectorStore) StoreUserInfo(userInfo *models.UserInfo) error {
	if userInfo == nil || strings.TrimSpace(userInfo.UserID) == "" {
		return fmt.Errorf("user info and user_id are required")
	}

	metadata := make(map[string]interface{}, 6)
	metadata["user_id"] = userInfo.UserID
	metadata["first_used"] = userInfo.FirstUsed
	metadata["last_active"] = userInfo.LastActive
	metadata["created_at"] = userInfo.CreatedAt
	metadata["updated_at"] = userInfo.UpdatedAt
	if userInfo.DeviceInfo != nil {
		metadata["device_info"] = userInfo.DeviceInfo
	}
	for k, v := range userInfo.Metadata {
		metadata[k] = v
	}

	dim := p.GetEmbeddingDimension()
	if dim <= 0 {
		return fmt.Errorf("Pinecone dimension is not configured")
	}
	// 用户记录通过确定性 ID 检索，向量用零向量占位即可
	zero := make([]float32, dim)

	return p.upsert(p.namespace, []pineconeUpsertVector{{
		ID:       "user:" + userInfo.UserID,
		Values:   zero,
		Metadata: metadata,
	}})
}

// GetUserInfo 获取用户信息
func (p *PineconeVectorStore) GetUserInfo(userID string) (*models.UserInfo, error) {
	record, err := p.fetchByID(context.Background(), p.namespace, "user:"+userID)
	if err != nil {
		return nil, err
	}
	if record == nil {
		return nil, fmt.Errorf("user not found")
	}

	userInfo := &models.UserInfo{
		UserID:   userID,
		Metadata: map[string]interface{}{},
	}
	if v, ok := record.Metadata["first_used"].(string); ok {
		userInfo.FirstUsed = v
	}
	if v, ok := record.Metadata["last_active"].(string); ok {
		userInfo.LastActive = v
	}
	if v, ok := record.Metadata["created_at"].(string); ok {
		userInfo.CreatedAt = v
	}
	if v, ok := record.Metadata["updated_at"].(string); ok {
		userInfo.UpdatedAt = v
	}
	if v, ok := record.Metadata["device_info"].(map[string]interface{}); ok {
		userInfo.DeviceInfo = v
	}
	return userInfo, nil
}

// CheckUserExists 检查用户是否存在
func (p *PineconeVectorStore) CheckUserExists(userID string) (bool, error) {
	record, err := p.fetchByID(context.Background(), p.namespace, "user:"+userID)
	if err != nil {
		return false, err
	}
	return record != nil, nil
}

// InitUserStorage 初始化用户存储（Pinecone 无需预建集合）
func (p *PineconeVectorStore) InitUserStorage() error {
	return p.EnsureCollection(p.namespace)
}

// UpdateVector 更新单个向量（Pinecone 无原地更新，使用 upsert 覆盖）
func (p *PineconeVectorStore) UpdateVector(ctx context.Context, req *models.VectorUpdateRequest) error {
	if req == nil || req.ID == "" {
		return fmt.Errorf("vector update request and id are required")
	}
	ns := p.resolveNamespace(req.CollectionName)
	return p.upsert(ns, []pineconeUpsertVector{{
		ID:       req.ID,
		Values:   req.NewVector,
		Metadata: req.Metadata,
	}})
}

// BatchUpdateVectors 批量更新向量
func (p *PineconeVectorStore) BatchUpdateVectors(ctx context.Context, req *models.BatchVectorUpdateRequest) error {
	if req == nil || len(req.Updates) == 0 {
		return fmt.Errorf("batch update request and updates are required")
	}
	ns := p.resolveNamespace(req.CollectionName)
	vectors := make([]pineconeUpsertVector, 0, len(req.Updates))
	for _, item := range req.Updates {
		vectors = append(vectors, pineconeUpsertVector{
			ID:       item.ID,
			Values:   item.Vector,
			Metadata: item.Metadata,
		})
	}
	return p.upsert(ns, vectors)
}

// GetVectorByID 根据ID获取向量
func (p *PineconeVectorStore) GetVectorByID(ctx context.Context, collectionName, vectorID string) (*models.VectorRecord, error) {
	return p.fetchByID(ctx, p.resolveNamespace(collectionName), vectorID)
}

// GetVectorsByUserID 获取指定用户的所有向量
func (p *PineconeVectorStore) GetVectorsByUserID(ctx context.Context, collectionName, userID string) ([]*models.VectorRecord, error) {
	dim := p.GetEmbeddingDimension()
	if dim <= 0 {
		return nil, fmt.Errorf("Pinecone dimension is not configured")
	}
	dummy := make([]float32, dim)
	filter := map[string]interface{}{
		"user_id": map[string]interface{}{"$eq": userID},
	}

	body := map[string]interface{}{
		"vector":          dummy,
		"topK":            10000, // Pinecone 单次查询上限
		"includeMetadata": true,
		"includeValues":   true,
		"filter":          filter,
	}
	if ns := p.resolveNamespace(collectionName); ns != "" {
		body["namespace"] = ns
	}

	var result struct {
		Matches []struct {
			ID       string                 `json:"id"`
			Values   []float32              `json:"values"`
			Metadata map[string]interface{} `json:"metadata"`
		} `json:"matches"`
	}
	if err := p.doJSON(ctx, "POST", "/query", nil, body, &result); err != nil {
		return nil, err
	}

	records := make([]*models.VectorRecord, 0, len(result.Matches))
	for _, m := range result.Matches {
		records = append(records, &models.VectorRecord{
			ID:             m.ID,
			CollectionName: p.resolveNamespace(collectionName),
			Vector:         m.Values,
			Metadata:       m.Metadata,
			UserID:         userID,
		})
	}
	return records, nil
}

// DeleteVectors 删除向量列表
func (p *PineconeVectorStore) DeleteVectors(ctx context.Context, collectionName string, vectorIDs []string) error {
	if len(vectorIDs) == 0 {
		return nil
	}
	body := map[string]interface{}{
		"ids": vectorIDs,
	}
	if ns := p.resolveNamespace(collectionName); ns != "" {
		body["namespace"] = ns
	}
	return p.doJSON(ctx, "POST", "/vectors/delete", nil, body, nil)
}

// CountVectorsByUserID 统计指定用户的向量数量
func (p *PineconeVectorStore) CountVectorsByUserID(ctx context.Context, collectionName, userID string) (int, error) {
	return p.countByFilter(p.resolveNamespace(collectionName), map[string]interface{}{
		"user_id": map[string]interface{}{"$eq": userID},
	})
}

// GetProvider 获取提供商类型
func (p *PineconeVectorStore) GetProvider() models.VectorStoreType {
	return models.VectorStoreTypePinecone
}

// DefaultCollection 获取默认命名空间
func (p *PineconeVectorStore) DefaultCollection() string {
	if p.namespace == "" {
		return "(default)"
	}
	return p.namespace
}

// buildPineconeFilter 根据搜索选项构建 Pinecone 元数据过滤器
func buildPineconeFilter(options *models.SearchOptions) map[string]interface{} {
	if options == nil {
		return nil
	}

	var conditions []map[string]interface{}
	if options.SessionID != "" {
		conditions = append(conditions, map[string]interface{}{
			"session_id": map[string]interface{}{"$eq": options.SessionID},
		})
	}
	if options.UserID != "" {
		conditions = append(conditions, map[string]interface{}{
			"user_id": map[string]interface{}{"$eq": options.UserID},
		})
	}
	for _, key := range []string{"tenant_id", "workspace_id"} {
		if value, ok := options.ExtraFilters[key].(string); ok && strings.TrimSpace(value) != "" {
			conditions = append(conditions, map[string]interface{}{
				key: map[string]interface{}{"$eq": value},
			})
		}
	}
	if excludeUserID, ok := options.ExtraFilters["user_id_ne"].(string); ok && excludeUserID != "" {
		conditions = append(conditions, map[string]interface{}{
			"user_id": map[string]interface{}{"$ne": excludeUserID},
		})
	}

	switch len(conditions) {
	case 0:
		return nil
	case 1:
		return conditions[0]
	default:
		return map[string]interface{}{"$and": conditions}
	}
}

// parsePineconeFilter 解析简单过滤条件字符串，格式：key="value"
func parsePineconeFilter(filter string) map[string]interface{} {
	filter = strings.TrimSpace(filter)
	if filter == "" {
		return nil
	}

	result := make(map[string]interface{})
	// 支持简单格式：key="value" 或 key=value
	parts := strings.SplitN(filter, "=", 2)
	if len(parts) != 2 {
		return nil
	}
	key := strings.TrimSpace(parts[0])
	value := strings.Trim(strings.TrimSpace(parts[1]), `"`)
	if key == "" {
		return nil
	}
	result[key] = map[string]interface{}{"$eq": value}
	return result
}