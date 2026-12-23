package vectorstore

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"hash/fnv"
	"io"
	"log"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"

	"github.com/contextkeeper/service/internal/models"
	"github.com/google/uuid"
)

// 本地向量存储常量
const (
	// localStoreSnapshotVersion 本地快照文件格式版本
	localStoreSnapshotVersion = 1
	// localDefaultDimension 未配置维度且无远端embedding时的默认维度
	localDefaultDimension = 768
	// localDefaultCollection 默认集合名称
	localDefaultCollection = "context_keeper"
	// localDefaultMetric 默认距离度量
	localDefaultMetric = "cosine"
	// localDefaultLimit 默认返回结果数量
	localDefaultLimit = 10
	// localMaxLimit 单次搜索结果数量上限
	localMaxLimit = 10000
	// localSnapshotFileName 默认快照文件名
	localSnapshotFileName = "local_vectors.json"
	// 记录类型标记
	localRecordKindMemory  = "memory"
	localRecordKindMessage = "message"
)

// localVectorRecord 本地存储中的单条向量记录
type localVectorRecord struct {
	ID          string                 `json:"id"`
	Vector      []float32              `json:"vector"`
	Content     string                 `json:"content,omitempty"`
	SessionID   string                 `json:"session_id,omitempty"`
	UserID      string                 `json:"user_id,omitempty"`
	Role        string                 `json:"role,omitempty"`
	ContentType string                 `json:"content_type,omitempty"`
	Priority    string                 `json:"priority,omitempty"`
	Kind        string                 `json:"kind,omitempty"`
	Timestamp   int64                  `json:"timestamp,omitempty"`
	Metadata    map[string]interface{} `json:"metadata,omitempty"`
	CreatedAt   time.Time              `json:"created_at"`
	UpdatedAt   time.Time              `json:"updated_at,omitempty"`
}

// localCollection 本地集合
type localCollection struct {
	Name        string                        `json:"name"`
	Dimension   int                           `json:"dimension"`
	Metric      string                        `json:"metric"`
	Description string                        `json:"description,omitempty"`
	Records     map[string]*localVectorRecord `json:"records"`
}

// localSnapshot 本地快照文件结构
type localSnapshot struct {
	Version     int                         `json:"version"`
	Dimension   int                         `json:"dimension"`
	UpdatedAt   time.Time                   `json:"updated_at"`
	Collections map[string]*localCollection `json:"collections"`
	Users       map[string]*models.UserInfo `json:"users,omitempty"`
}

// 编译期校验接口实现完整性
var _ models.VectorStore = (*LocalVectorStore)(nil)

// LocalVectorStore 本地向量存储实现
//
// 该实现不依赖任何外部向量数据库：
//   - 向量与元数据保存在进程内，并可选地持久化到本地 JSON 快照文件；
//   - embedding 优先调用配置的 HTTP 接口（Ollama / OpenAI 兼容 / 阿里云格式），
//     未配置接口时退化为确定性的本地哈希向量，保证完全离线可用。
//
// 相似度阈值说明：与线上 Qdrant 实现保持一致，底层向量搜索不做阈值过滤，
// 仅文本搜索在未设置 SkipThreshold 时按配置阈值过滤，避免影响机器遗忘等
// 需要完整候选集的调用方。
//
// 安全说明：快照文件为明文 JSON，仅适用于单机或离线调试场景；
// 生产环境请使用 Qdrant 等具备访问控制的向量数据库，或确保数据目录本身加密。
type LocalVectorStore struct {
	mu sync.RWMutex

	config *models.VectorStoreConfig

	defaultCollection   string
	metric              string
	dimension           int
	similarityThreshold float64

	dataDir      string
	snapshotPath string
	persist      bool

	embeddingEndpoint string
	embeddingAPIKey   string
	embeddingModel    string
	httpClient        *http.Client

	collections map[string]*localCollection
	users       map[string]*models.UserInfo

	securityService interface {
		ScanContent(text string) (bool, []interface{}, string)
		DetectAndRedact(text string) (string, []interface{})
	}
}

// NewLocalVectorStore 创建本地向量存储实例
func NewLocalVectorStore(config *models.VectorStoreConfig) (*LocalVectorStore, error) {
	if config == nil {
		return nil, fmt.Errorf("本地向量存储配置不能为空")
	}

	store := &LocalVectorStore{
		config:      config,
		collections: make(map[string]*localCollection),
		users:       make(map[string]*models.UserInfo),
		persist:     true,
		httpClient: &http.Client{
			Timeout: 30 * time.Second,
		},
	}
	store.applyConfig(config)

	if err := store.loadSnapshot(); err != nil {
		return nil, err
	}
	if err := store.EnsureCollection(store.defaultCollection); err != nil {
		return nil, err
	}

	log.Printf("[本地向量存储] ✅ 初始化完成: dir=%s, collection=%s, dimension=%d, metric=%s, mode=%s",
		store.dataDir, store.defaultCollection, store.dimension, store.metric, store.embeddingMode())
	return store, nil
}

// applyConfig 将配置应用到本地存储
func (l *LocalVectorStore) applyConfig(config *models.VectorStoreConfig) {
	embeddingConfig := config.EmbeddingConfig
	if embeddingConfig == nil {
		embeddingConfig = &models.EmbeddingConfig{}
	}
	databaseConfig := config.DatabaseConfig
	if databaseConfig == nil {
		databaseConfig = &models.DatabaseConfig{}
	}

	l.defaultCollection = firstNonEmptyString(
		os.Getenv("VECTOR_DB_COLLECTION"),
		os.Getenv("LOCAL_VECTOR_COLLECTION"),
		config.DefaultCollection,
		databaseConfig.Collection,
		localDefaultCollection,
	)
	l.metric = normalizeLocalMetric(firstNonEmptyString(
		os.Getenv("LOCAL_VECTOR_METRIC"),
		databaseConfig.Metric,
		localDefaultMetric,
	))
	l.similarityThreshold = config.SimilarityThreshold
	if l.similarityThreshold <= 0 {
		l.similarityThreshold = 0.3
	}

	l.dimension = embeddingConfig.Dimension
	if l.dimension <= 0 {
		l.dimension = getEnvInt("LOCAL_VECTOR_DIMENSION", 0)
	}
	if l.dimension <= 0 {
		l.dimension = localDefaultDimension
	}

	l.embeddingEndpoint = strings.TrimSpace(embeddingConfig.APIEndpoint)
	if l.embeddingEndpoint == "" {
		if ollamaHost := strings.TrimSpace(os.Getenv("OLLAMA_HOST")); ollamaHost != "" {
			l.embeddingEndpoint = strings.TrimRight(ollamaHost, "/") + "/api/embeddings"
		}
	}
	l.embeddingAPIKey = embeddingConfig.APIKey
	l.embeddingModel = firstNonEmptyString(
		embeddingConfig.Model,
		os.Getenv("EMBEDDING_MODEL"),
		"nomic-embed-text",
	)

	dataDir := strings.TrimSpace(os.Getenv("LOCAL_VECTOR_DIR"))
	if dataDir == "" {
		dataDir = getExtraParam(databaseConfig.ExtraParams, "data_dir", "")
	}
	if dataDir == "" && databaseConfig.Endpoint != "" && !strings.Contains(databaseConfig.Endpoint, "://") {
		// 本地模式下 Endpoint 允许直接填写目录路径
		dataDir = databaseConfig.Endpoint
	}
	if dataDir == "" {
		dataDir = filepath.Join("data", "vectorstore")
	}
	if abs, err := filepath.Abs(dataDir); err == nil {
		dataDir = abs
	}
	l.dataDir = dataDir

	fileName := firstNonEmptyString(
		os.Getenv("LOCAL_VECTOR_FILE"),
		getExtraParam(databaseConfig.ExtraParams, "file_name", ""),
		localSnapshotFileName,
	)
	l.snapshotPath = filepath.Join(dataDir, filepath.Base(fileName))

	if raw, exists := databaseConfig.ExtraParams["persist"]; exists {
		l.persist = parseLocalBool(raw, l.persist)
	}
	if envPersist := strings.TrimSpace(os.Getenv("LOCAL_VECTOR_PERSIST")); envPersist != "" {
		l.persist = parseLocalBool(envPersist, l.persist)
	}
}

// loadSnapshot 加载本地快照
func (l *LocalVectorStore) loadSnapshot() error {
	l.mu.Lock()
	defer l.mu.Unlock()

	if !l.persist {
		log.Printf("[本地向量存储] 未启用持久化，使用纯内存模式")
		return nil
	}

	data, err := os.ReadFile(l.snapshotPath)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return nil
		}
		return fmt.Errorf("读取本地向量快照失败: %w", err)
	}

	var snapshot localSnapshot
	if err := json.Unmarshal(data, &snapshot); err != nil {
		return fmt.Errorf("解析本地向量快照失败: %w", err)
	}
	if snapshot.Version > localStoreSnapshotVersion {
		return fmt.Errorf("本地向量快照版本 %d 高于支持的版本 %d", snapshot.Version, localStoreSnapshotVersion)
	}

	if snapshot.Collections != nil {
		l.collections = snapshot.Collections
	}
	if snapshot.Users != nil {
		l.users = snapshot.Users
	}

	for name, collection := range l.collections {
		if collection == nil {
			delete(l.collections, name)
			continue
		}
		collection.Name = name
		if collection.Records == nil {
			collection.Records = make(map[string]*localVectorRecord)
		}
		if collection.Metric == "" {
			collection.Metric = l.metric
		}
		collection.Metric = normalizeLocalMetric(collection.Metric)
		if collection.Dimension <= 0 {
			collection.Dimension = l.dimension
		}
	}

	// 快照中的维度代表已落盘数据的真实维度，必须优先采用，否则新旧向量不可比较
	if snapshot.Dimension > 0 && snapshot.Dimension != l.dimension {
		log.Printf("[本地向量存储] 快照维度 %d 与配置维度 %d 不一致，按快照维度加载", snapshot.Dimension, l.dimension)
		l.dimension = snapshot.Dimension
	}

	log.Printf("[本地向量存储] ✅ 已加载快照: %s (集合=%d)", l.snapshotPath, len(l.collections))
	return nil
}

// saveLocked 持久化当前状态，调用方必须持有写锁
func (l *LocalVectorStore) saveLocked() error {
	if !l.persist || l.snapshotPath == "" {
		return nil
	}

	snapshot := localSnapshot{
		Version:     localStoreSnapshotVersion,
		Dimension:   l.dimension,
		UpdatedAt:   time.Now().UTC(),
		Collections: l.collections,
		Users:       l.users,
	}

	data, err := json.Marshal(snapshot)
	if err != nil {
		return fmt.Errorf("序列化本地向量快照失败: %w", err)
	}

	dir := filepath.Dir(l.snapshotPath)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return fmt.Errorf("创建本地向量存储目录失败: %w", err)
	}

	tmpFile, err := os.CreateTemp(dir, ".local_vectors-*.tmp")
	if err != nil {
		return fmt.Errorf("创建本地向量临时文件失败: %w", err)
	}
	tmpPath := tmpFile.Name()

	if _, err := tmpFile.Write(data); err != nil {
		tmpFile.Close()
		os.Remove(tmpPath)
		return fmt.Errorf("写入本地向量快照失败: %w", err)
	}
	if err := tmpFile.Sync(); err != nil {
		tmpFile.Close()
		os.Remove(tmpPath)
		return fmt.Errorf("同步本地向量快照失败: %w", err)
	}
	if err := tmpFile.Close(); err != nil {
		os.Remove(tmpPath)
		return fmt.Errorf("关闭本地向量快照失败: %w", err)
	}
	if err := os.Rename(tmpPath, l.snapshotPath); err != nil {
		os.Remove(tmpPath)
		return fmt.Errorf("替换本地向量快照失败: %w", err)
	}

	return nil
}

// =============================================================================
// EmbeddingProvider 接口实现
// =============================================================================

// GenerateEmbedding 将文本转换为向量表示
func (l *LocalVectorStore) GenerateEmbedding(text string) ([]float32, error) {
	if strings.TrimSpace(text) == "" {
		return nil, fmt.Errorf("待向量化文本不能为空")
	}

	if l.embeddingEndpoint == "" {
		return l.generateFallbackEmbedding(text), nil
	}

	vector, err := l.generateRemoteEmbedding(context.Background(), text)
	if err != nil {
		return nil, err
	}
	return l.adoptDimension(vector)
}

// generateRemoteEmbedding 调用远端 embedding 接口
func (l *LocalVectorStore) generateRemoteEmbedding(ctx context.Context, text string) ([]float32, error) {
	payload := map[string]interface{}{
		"model": l.embeddingModel,
	}
	if isOllamaEmbeddingEndpoint(l.embeddingEndpoint) {
		payload["prompt"] = text
	} else {
		payload["input"] = text
	}

	body, err := json.Marshal(payload)
	if err != nil {
		return nil, fmt.Errorf("序列化embedding请求失败: %w", err)
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, l.embeddingEndpoint, bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("创建embedding请求失败: %w", err)
	}
	req.Header.Set("Content-Type", "application/json; charset=utf-8")
	if l.embeddingAPIKey != "" {
		req.Header.Set("Authorization", "Bearer "+l.embeddingAPIKey)
	}

	resp, err := l.httpClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("调用embedding接口失败: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode < http.StatusOK || resp.StatusCode >= http.StatusMultipleChoices {
		respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
		return nil, fmt.Errorf("embedding接口返回状态 %d: %s", resp.StatusCode, strings.TrimSpace(string(respBody)))
	}

	var result struct {
		Embedding  []float32   `json:"embedding"`
		Embeddings [][]float32 `json:"embeddings"`
		Data       []struct {
			Embedding []float32 `json:"embedding"`
		} `json:"data"`
		Output struct {
			Embeddings []struct {
				Embedding []float32 `json:"embedding"`
			} `json:"embeddings"`
		} `json:"output"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("解析embedding响应失败: %w", err)
	}

	switch {
	case len(result.Embedding) > 0:
		return result.Embedding, nil
	case len(result.Embeddings) > 0 && len(result.Embeddings[0]) > 0:
		return result.Embeddings[0], nil
	case len(result.Data) > 0 && len(result.Data[0].Embedding) > 0:
		return result.Data[0].Embedding, nil
	case len(result.Output.Embeddings) > 0 && len(result.Output.Embeddings[0].Embedding) > 0:
		return result.Output.Embeddings[0].Embedding, nil
	default:
		return nil, fmt.Errorf("embedding接口未返回向量数据")
	}
}

// generateFallbackEmbedding 生成确定性的本地哈希向量（无需外部服务）
func (l *LocalVectorStore) generateFallbackEmbedding(text string) []float32 {
	dimension := l.GetEmbeddingDimension()
	if dimension <= 0 {
		dimension = localDefaultDimension
	}

	vector := make([]float32, dimension)
	counts := make(map[string]int)
	for _, token := range tokenizeLocalText(text) {
		counts[token]++
	}

	for token, count := range counts {
		hasher := fnv.New64a()
		_, _ = hasher.Write([]byte(token))
		sum := hasher.Sum64()

		index := int(sum % uint64(dimension))
		sign := 1.0
		if sum&(1<<63) != 0 {
			sign = -1
		}
		// 使用亚线性词频，避免长文本被少数高频词主导
		weight := 1 + math.Log(float64(count))
		vector[index] += float32(sign * weight)
	}

	normalizeLocalVector(vector)
	return vector
}

// adoptDimension 校验远端返回的向量维度，必要时在空库场景下自动采用
func (l *LocalVectorStore) adoptDimension(vector []float32) ([]float32, error) {
	if len(vector) == 0 {
		return nil, fmt.Errorf("embedding接口返回空向量")
	}

	l.mu.Lock()
	defer l.mu.Unlock()

	if len(vector) == l.dimension {
		return vector, nil
	}

	if !l.hasRecordsLocked() {
		log.Printf("[本地向量存储] 自动采用embedding维度 %d（配置维度 %d）", len(vector), l.dimension)
		l.dimension = len(vector)
		for _, collection := range l.collections {
			if len(collection.Records) == 0 {
				collection.Dimension = len(vector)
			}
		}
		if err := l.saveLocked(); err != nil {
			return nil, err
		}
		return vector, nil
	}

	return nil, fmt.Errorf("embedding维度 %d 与本地存储维度 %d 不一致", len(vector), l.dimension)
}

// GetEmbeddingDimension 获取向量维度
func (l *LocalVectorStore) GetEmbeddingDimension() int {
	l.mu.RLock()
	defer l.mu.RUnlock()
	return l.dimension
}

// =============================================================================
// MemoryStorage 接口实现
// =============================================================================

// StoreMemory 存储记忆到本地向量存储
func (l *LocalVectorStore) StoreMemory(memory *models.Memory) error {
	if memory == nil {
		return fmt.Errorf("memory 不能为空")
	}
	if strings.TrimSpace(memory.SessionID) == "" {
		return fmt.Errorf("memory session_id 不能为空")
	}
	if strings.TrimSpace(memory.ID) == "" {
		memory.ID = uuid.NewString()
	}
	if strings.TrimSpace(memory.UserID) == "" {
		log.Printf("[本地向量存储] ⚠️ 记忆 %s 未携带 user_id，将无法按用户隔离", memory.ID)
	}

	contentToEmbed := l.redactText(&memory.Content)

	record := &localVectorRecord{
		ID:        memory.ID,
		Content:   memory.Content,
		SessionID: memory.SessionID,
		UserID:    memory.UserID,
		Priority:  memory.Priority,
		Kind:      localRecordKindMemory,
		Timestamp: memory.Timestamp,
		Metadata:  copyLocalMetadata(memory.Metadata),
	}
	if record.Timestamp == 0 {
		record.Timestamp = time.Now().Unix()
	}
	if memory.BizType != 0 {
		record.Metadata["biz_type"] = memory.BizType
	}
	if memory.Workspace != "" {
		record.Metadata["workspace"] = memory.Workspace
	}
	record.Metadata["memory_id"] = memory.ID

	vector, err := l.resolveEmbedding(contentToEmbed, memory.Vector)
	if err != nil {
		return fmt.Errorf("生成记忆向量失败: %w", err)
	}
	record.Vector = vector

	return l.upsertRecord(l.defaultCollection, record)
}

// StoreMessage 存储消息到本地向量存储
func (l *LocalVectorStore) StoreMessage(message *models.Message) error {
	if message == nil {
		return fmt.Errorf("message 不能为空")
	}
	if strings.TrimSpace(message.SessionID) == "" {
		return fmt.Errorf("message session_id 不能为空")
	}
	if strings.TrimSpace(message.ID) == "" {
		message.ID = uuid.NewString()
	}
	if strings.TrimSpace(message.UserID) == "" {
		log.Printf("[本地向量存储] ⚠️ 消息 %s 未携带 user_id，将无法按用户隔离", message.ID)
	}

	contentToEmbed := l.redactText(&message.Content)

	record := &localVectorRecord{
		ID:          message.ID,
		Content:     message.Content,
		SessionID:   message.SessionID,
		UserID:      message.UserID,
		Role:        message.Role,
		ContentType: message.ContentType,
		Priority:    message.Priority,
		Kind:        localRecordKindMessage,
		Timestamp:   message.Timestamp,
		Metadata:    copyLocalMetadata(message.Metadata),
	}
	if record.Timestamp == 0 {
		record.Timestamp = time.Now().Unix()
	}
	record.Metadata["message_id"] = message.ID

	vector, err := l.resolveEmbedding(contentToEmbed, message.Vector)
	if err != nil {
		return fmt.Errorf("生成消息向量失败: %w", err)
	}
	record.Vector = vector

	return l.upsertRecord(l.defaultCollection, record)
}

// CountMemories 统计指定会话的记忆数量
func (l *LocalVectorStore) CountMemories(sessionID string) (int, error) {
	l.mu.RLock()
	defer l.mu.RUnlock()

	collection, exists := l.collections[l.defaultCollection]
	if !exists {
		return 0, nil
	}

	count := 0
	for _, record := range collection.Records {
		if record.Kind != localRecordKindMemory {
			continue
		}
		if sessionID != "" && record.SessionID != sessionID {
			continue
		}
		count++
	}
	return count, nil
}

// StoreEnhancedMemory 存储增强的多维度记忆
func (l *LocalVectorStore) StoreEnhancedMemory(memory *models.EnhancedMemory) error {
	if memory == nil || memory.Memory == nil {
		return fmt.Errorf("enhanced memory 不能为空")
	}

	base := *memory.Memory
	base.Metadata = mergeLocalMetadata(base.Metadata, enhancedMemoryMetadata(memory))
	if len(memory.SemanticVector) > 0 && len(base.Vector) == 0 {
		base.Vector = memory.SemanticVector
	}

	if err := l.StoreMemory(&base); err != nil {
		return err
	}
	memory.Memory.ID = base.ID
	memory.Memory.Vector = base.Vector
	return nil
}

// StoreEnhancedMessage 存储增强的多维度消息
func (l *LocalVectorStore) StoreEnhancedMessage(message *models.EnhancedMessage) error {
	if message == nil || message.Message == nil {
		return fmt.Errorf("enhanced message 不能为空")
	}

	base := *message.Message
	base.Metadata = mergeLocalMetadata(base.Metadata, enhancedMessageMetadata(message))
	if len(message.SemanticVector) > 0 && len(base.Vector) == 0 {
		base.Vector = message.SemanticVector
	}

	if err := l.StoreMessage(&base); err != nil {
		return err
	}
	message.Message.ID = base.ID
	message.Message.Vector = base.Vector
	return nil
}

// =============================================================================
// VectorSearcher 接口实现
// =============================================================================

// SearchByVector 使用向量进行相似度搜索
func (l *LocalVectorStore) SearchByVector(ctx context.Context, vector []float32, options *models.SearchOptions) ([]models.SearchResult, error) {
	return l.SearchByVectorInCollection(ctx, l.DefaultCollection(), vector, options)
}

// SearchByVectorInCollection 在指定集合中使用向量搜索
func (l *LocalVectorStore) SearchByVectorInCollection(ctx context.Context, collectionName string, vector []float32, options *models.SearchOptions) ([]models.SearchResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if len(vector) == 0 {
		return nil, fmt.Errorf("搜索向量不能为空")
	}
	// 底层向量搜索不做阈值过滤，保证机器遗忘等调用方拿到完整候选集
	return l.searchInCollection(collectionName, vector, options, false)
}

// SearchByText 使用文本进行搜索（内部转换为向量）
func (l *LocalVectorStore) SearchByText(ctx context.Context, query string, options *models.SearchOptions) ([]models.SearchResult, error) {
	return l.SearchByTextInCollection(ctx, l.DefaultCollection(), query, options)
}

// SearchByTextInCollection 在指定集合中使用文本搜索
func (l *LocalVectorStore) SearchByTextInCollection(ctx context.Context, collectionName, query string, options *models.SearchOptions) ([]models.SearchResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}

	vector, err := l.GenerateEmbedding(query)
	if err != nil {
		return nil, fmt.Errorf("生成查询向量失败: %w", err)
	}

	applyThreshold := options == nil || !options.SkipThreshold
	return l.searchInCollection(collectionName, vector, options, applyThreshold)
}

// SearchByID 根据ID精确搜索
func (l *LocalVectorStore) SearchByID(ctx context.Context, id string, options *models.SearchOptions) ([]models.SearchResult, error) {
	return l.SearchByIDInCollection(ctx, l.DefaultCollection(), id, options)
}

// SearchByIDInCollection 在指定集合中按ID精确搜索
func (l *LocalVectorStore) SearchByIDInCollection(ctx context.Context, collectionName, id string, options *models.SearchOptions) ([]models.SearchResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if strings.TrimSpace(id) == "" {
		return nil, fmt.Errorf("搜索ID不能为空")
	}

	opts := l.normalizeOptions(options)
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.RLock()
	defer l.mu.RUnlock()

	collection, exists := l.collections[collectionName]
	if !exists {
		return []models.SearchResult{}, nil
	}
	record, exists := collection.Records[id]
	if !exists {
		return []models.SearchResult{}, nil
	}
	if !localRecordMatches(record, opts) {
		return []models.SearchResult{}, nil
	}

	return []models.SearchResult{localRecordToSearchResult(record, 1.0)}, nil
}

// SearchByFilter 根据过滤条件搜索
func (l *LocalVectorStore) SearchByFilter(ctx context.Context, filter string, options *models.SearchOptions) ([]models.SearchResult, error) {
	return l.SearchByFilterInCollection(ctx, l.DefaultCollection(), filter, options)
}

// SearchByFilterInCollection 在指定集合中按过滤条件搜索
func (l *LocalVectorStore) SearchByFilterInCollection(ctx context.Context, collectionName, filter string, options *models.SearchOptions) ([]models.SearchResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}

	conditions, err := parseLocalFilter(filter)
	if err != nil {
		return nil, err
	}

	opts := l.normalizeOptions(options)
	if opts.ExtraFilters == nil {
		opts.ExtraFilters = make(map[string]interface{}, len(conditions))
	}
	for key, value := range conditions {
		opts.ExtraFilters[key] = value
	}
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.RLock()
	collection, exists := l.collections[collectionName]
	matches := make([]localVectorRecord, 0)
	if exists {
		for _, record := range collection.Records {
			if localRecordMatches(record, opts) {
				matches = append(matches, *record)
			}
		}
	}
	l.mu.RUnlock()

	// 过滤查询没有相似度语义，按时间倒序返回
	sort.SliceStable(matches, func(i, j int) bool {
		if matches[i].Timestamp == matches[j].Timestamp {
			return matches[i].ID < matches[j].ID
		}
		return matches[i].Timestamp > matches[j].Timestamp
	})

	limit := opts.Limit
	if limit <= 0 {
		limit = localDefaultLimit
	}
	if limit > localMaxLimit {
		limit = localMaxLimit
	}
	if len(matches) > limit {
		matches = matches[:limit]
	}

	results := make([]models.SearchResult, 0, len(matches))
	for i := range matches {
		results = append(results, localRecordToSearchResult(&matches[i], 1.0))
	}
	return results, nil
}

// searchInCollection 在指定集合中执行向量搜索
func (l *LocalVectorStore) searchInCollection(collectionName string, vector []float32, options *models.SearchOptions, applyThreshold bool) ([]models.SearchResult, error) {
	opts := l.normalizeOptions(options)
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.RLock()
	collection, exists := l.collections[collectionName]
	dimension := l.dimension
	metric := l.metric
	threshold := l.similarityThreshold
	records := make([]localVectorRecord, 0)
	if exists {
		dimension = collection.Dimension
		metric = collection.Metric
		for _, record := range collection.Records {
			if localRecordMatches(record, opts) {
				records = append(records, *record)
			}
		}
	}
	l.mu.RUnlock()

	if exists && len(vector) != dimension && dimension > 0 {
		return nil, fmt.Errorf("搜索向量维度 %d 与集合 %s 维度 %d 不一致", len(vector), collectionName, dimension)
	}

	type scoredRecord struct {
		record localVectorRecord
		score  float64
	}

	scored := make([]scoredRecord, 0, len(records))
	for _, record := range records {
		if len(record.Vector) != len(vector) {
			log.Printf("[本地向量存储] 跳过维度不一致的记录: id=%s, 记录维度=%d", record.ID, len(record.Vector))
			continue
		}
		score := scoreLocalVectors(vector, record.Vector, metric)
		if applyThreshold && threshold > 0 && score < threshold {
			continue
		}
		scored = append(scored, scoredRecord{record: record, score: score})
	}

	sort.SliceStable(scored, func(i, j int) bool {
		if scored[i].score == scored[j].score {
			return scored[i].record.Timestamp > scored[j].record.Timestamp
		}
		return scored[i].score > scored[j].score
	})

	limit := opts.Limit
	if limit <= 0 {
		limit = localDefaultLimit
	}
	if limit > localMaxLimit {
		limit = localMaxLimit
	}
	if len(scored) > limit {
		scored = scored[:limit]
	}

	results := make([]models.SearchResult, 0, len(scored))
	for i := range scored {
		results = append(results, localRecordToSearchResult(&scored[i].record, scored[i].score))
	}

	log.Printf("[本地向量存储] ✅ 搜索完成: collection=%s, 候选=%d, 返回=%d", collectionName, len(records), len(results))
	return results, nil
}

// =============================================================================
// CollectionManager 接口实现
// =============================================================================

// EnsureCollection 确保集合存在，不存在则创建
func (l *LocalVectorStore) EnsureCollection(collectionName string) error {
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.Lock()
	defer l.mu.Unlock()

	if _, err := l.collectionLocked(collectionName, true); err != nil {
		return err
	}
	return l.saveLocked()
}

// CreateCollection 创建新集合
func (l *LocalVectorStore) CreateCollection(name string, config *models.CollectionConfig) error {
	name = strings.TrimSpace(name)
	if name == "" {
		return fmt.Errorf("集合名称不能为空")
	}

	dimension := 0
	metric := ""
	description := ""
	if config != nil {
		dimension = config.Dimension
		metric = config.Metric
		description = config.Description
	}
	if dimension <= 0 {
		dimension = l.GetEmbeddingDimension()
	}
	if metric == "" {
		metric = l.metric
	}

	l.mu.Lock()
	defer l.mu.Unlock()

	if _, exists := l.collections[name]; exists {
		return fmt.Errorf("集合 %s 已存在", name)
	}

	l.collections[name] = &localCollection{
		Name:        name,
		Dimension:   dimension,
		Metric:      normalizeLocalMetric(metric),
		Description: description,
		Records:     make(map[string]*localVectorRecord),
	}

	if err := l.saveLocked(); err != nil {
		return err
	}
	log.Printf("[本地向量存储] ✅ 集合创建成功: %s (维度=%d, 度量=%s)", name, dimension, normalizeLocalMetric(metric))
	return nil
}

// DeleteCollection 删除集合
func (l *LocalVectorStore) DeleteCollection(name string) error {
	name = l.resolveCollectionName(name)

	l.mu.Lock()
	defer l.mu.Unlock()

	delete(l.collections, name)
	if err := l.saveLocked(); err != nil {
		return err
	}
	log.Printf("[本地向量存储] ✅ 集合已删除: %s", name)
	return nil
}

// CollectionExists 检查集合是否存在
func (l *LocalVectorStore) CollectionExists(name string) (bool, error) {
	name = l.resolveCollectionName(name)

	l.mu.RLock()
	defer l.mu.RUnlock()

	_, exists := l.collections[name]
	return exists, nil
}

// =============================================================================
// UserDataStorage 接口实现
// =============================================================================

// StoreUserInfo 存储用户信息
func (l *LocalVectorStore) StoreUserInfo(userInfo *models.UserInfo) error {
	if userInfo == nil {
		return fmt.Errorf("user info 不能为空")
	}
	userID := strings.TrimSpace(userInfo.UserID)
	if userID == "" {
		return fmt.Errorf("user_id 不能为空")
	}

	now := time.Now().UTC().Format(time.RFC3339)
	stored := *userInfo
	stored.UserID = userID

	l.mu.Lock()
	defer l.mu.Unlock()

	if stored.CreatedAt == "" {
		if existing, exists := l.users[userID]; exists && existing.CreatedAt != "" {
			stored.CreatedAt = existing.CreatedAt
		} else {
			stored.CreatedAt = now
		}
	}
	stored.UpdatedAt = now

	l.users[userID] = &stored
	return l.saveLocked()
}

// GetUserInfo 获取用户信息
func (l *LocalVectorStore) GetUserInfo(userID string) (*models.UserInfo, error) {
	l.mu.RLock()
	defer l.mu.RUnlock()

	userInfo, exists := l.users[userID]
	if !exists {
		return nil, fmt.Errorf("用户 %s 不存在", userID)
	}
	copied := *userInfo
	return &copied, nil
}

// CheckUserExists 检查用户是否存在
func (l *LocalVectorStore) CheckUserExists(userID string) (bool, error) {
	l.mu.RLock()
	defer l.mu.RUnlock()

	_, exists := l.users[userID]
	return exists, nil
}

// InitUserStorage 初始化用户存储
func (l *LocalVectorStore) InitUserStorage() error {
	l.mu.Lock()
	defer l.mu.Unlock()

	if l.users == nil {
		l.users = make(map[string]*models.UserInfo)
	}
	return l.saveLocked()
}

// =============================================================================
// VectorUpdater 接口实现（机器遗忘支持）
// =============================================================================

// UpdateVector 更新单个向量
func (l *LocalVectorStore) UpdateVector(ctx context.Context, req *models.VectorUpdateRequest) error {
	if req == nil {
		return fmt.Errorf("vector update request 不能为空")
	}
	return l.BatchUpdateVectors(ctx, &models.BatchVectorUpdateRequest{
		CollectionName: req.CollectionName,
		Updates: []models.VectorUpdateItem{{
			ID:       req.ID,
			Vector:   req.NewVector,
			Metadata: req.Metadata,
		}},
	})
}

// BatchUpdateVectors 批量更新向量
func (l *LocalVectorStore) BatchUpdateVectors(ctx context.Context, req *models.BatchVectorUpdateRequest) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if req == nil {
		return fmt.Errorf("batch vector update request 不能为空")
	}
	if len(req.Updates) == 0 {
		return nil
	}

	collectionName := l.resolveCollectionName(req.CollectionName)

	l.mu.Lock()
	defer l.mu.Unlock()

	collection, exists := l.collections[collectionName]
	if !exists {
		return fmt.Errorf("集合 %s 不存在", collectionName)
	}

	for _, update := range req.Updates {
		if err := validateLocalVectorUpdate(update, collection.Dimension); err != nil {
			return err
		}
		record, exists := collection.Records[update.ID]
		if !exists {
			return fmt.Errorf("向量 %s 不存在于集合 %s", update.ID, collectionName)
		}

		record.Vector = append([]float32(nil), update.Vector...)
		if len(update.Metadata) > 0 {
			merged := copyLocalMetadata(record.Metadata)
			for key, value := range update.Metadata {
				merged[key] = value
			}
			record.Metadata = merged
		}
		record.UpdatedAt = time.Now().UTC()
	}

	return l.saveLocked()
}

// GetVectorByID 根据ID获取向量
func (l *LocalVectorStore) GetVectorByID(ctx context.Context, collectionName, vectorID string) (*models.VectorRecord, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if strings.TrimSpace(vectorID) == "" {
		return nil, fmt.Errorf("vector id 不能为空")
	}
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.RLock()
	defer l.mu.RUnlock()

	collection, exists := l.collections[collectionName]
	if !exists {
		return nil, fmt.Errorf("向量 %s 不存在于集合 %s", vectorID, collectionName)
	}
	record, exists := collection.Records[vectorID]
	if !exists {
		return nil, fmt.Errorf("向量 %s 不存在于集合 %s", vectorID, collectionName)
	}
	return localRecordToVectorRecord(collectionName, record), nil
}

// GetVectorsByUserID 获取指定用户的所有向量
func (l *LocalVectorStore) GetVectorsByUserID(ctx context.Context, collectionName, userID string) ([]*models.VectorRecord, error) {
	return l.getVectorsByScope(ctx, collectionName, userID, "", "")
}

// GetVectorsByUserAndSessionID 获取指定用户与会话的向量
func (l *LocalVectorStore) GetVectorsByUserAndSessionID(ctx context.Context, collectionName, userID, sessionID string) ([]*models.VectorRecord, error) {
	if strings.TrimSpace(sessionID) == "" {
		return nil, fmt.Errorf("session_id 不能为空")
	}
	return l.getVectorsByScope(ctx, collectionName, userID, sessionID, "")
}

// DeleteVectors 删除向量列表
func (l *LocalVectorStore) DeleteVectors(ctx context.Context, collectionName string, vectorIDs []string) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if len(vectorIDs) == 0 {
		return nil
	}
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.Lock()
	defer l.mu.Unlock()

	collection, exists := l.collections[collectionName]
	if !exists {
		return nil
	}
	for _, vectorID := range vectorIDs {
		if vectorID == "" {
			return fmt.Errorf("vector id 不能为空")
		}
		delete(collection.Records, vectorID)
	}
	return l.saveLocked()
}

// DeleteVectorsByUserAndSessionID 按用户与会话删除向量，返回删除前的数量
func (l *LocalVectorStore) DeleteVectorsByUserAndSessionID(ctx context.Context, collectionName, userID, sessionID string) (int, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	if strings.TrimSpace(userID) == "" || strings.TrimSpace(sessionID) == "" {
		return 0, fmt.Errorf("user_id 与 session_id 不能为空")
	}
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.Lock()
	defer l.mu.Unlock()

	collection, exists := l.collections[collectionName]
	if !exists {
		return 0, nil
	}

	deleted := 0
	for id, record := range collection.Records {
		if record.UserID == userID && record.SessionID == sessionID {
			delete(collection.Records, id)
			deleted++
		}
	}
	if deleted == 0 {
		return 0, nil
	}
	if err := l.saveLocked(); err != nil {
		return 0, err
	}
	return deleted, nil
}

// CountVectorsByUserID 统计指定用户的向量数量
func (l *LocalVectorStore) CountVectorsByUserID(ctx context.Context, collectionName, userID string) (int, error) {
	return l.countVectorsByScope(ctx, collectionName, userID, "", "")
}

// CountVectorsByUserAndSessionID 统计指定用户与会话的向量数量
func (l *LocalVectorStore) CountVectorsByUserAndSessionID(ctx context.Context, collectionName, userID, sessionID string) (int, error) {
	if strings.TrimSpace(sessionID) == "" {
		return 0, fmt.Errorf("session_id 不能为空")
	}
	return l.countVectorsByScope(ctx, collectionName, userID, sessionID, "")
}

// CountVectorsByUserSessionAndDocID 统计指定用户、会话与文档的向量数量
func (l *LocalVectorStore) CountVectorsByUserSessionAndDocID(ctx context.Context, collectionName, userID, sessionID, docID string) (int, error) {
	if strings.TrimSpace(sessionID) == "" || strings.TrimSpace(docID) == "" {
		return 0, fmt.Errorf("session_id 与 doc_id 不能为空")
	}
	return l.countVectorsByScope(ctx, collectionName, userID, sessionID, docID)
}

// =============================================================================
// 其他辅助方法
// =============================================================================

// GetProvider 获取提供商类型
func (l *LocalVectorStore) GetProvider() models.VectorStoreType {
	return models.VectorStoreTypeLocal
}

// GetConfig 获取配置
func (l *LocalVectorStore) GetConfig() *models.VectorStoreConfig {
	return l.config
}

// DefaultCollection 获取默认集合名称
func (l *LocalVectorStore) DefaultCollection() string {
	l.mu.RLock()
	defer l.mu.RUnlock()
	return l.defaultCollection
}

// DataDir 获取本地数据目录
func (l *LocalVectorStore) DataDir() string {
	return l.dataDir
}

// SnapshotPath 获取本地快照文件路径
func (l *LocalVectorStore) SnapshotPath() string {
	return l.snapshotPath
}

// SetSecurityService 设置安全服务（用于向量化前的脱敏保护）
func (l *LocalVectorStore) SetSecurityService(service interface {
	ScanContent(text string) (bool, []interface{}, string)
	DetectAndRedact(text string) (string, []interface{})
}) {
	l.securityService = service
}

// Flush 主动落盘（写入是同步完成的，这里用于显式刷新）
func (l *LocalVectorStore) Flush() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.saveLocked()
}

// Close 关闭本地存储
func (l *LocalVectorStore) Close() error {
	return l.Flush()
}

// =============================================================================
// 内部辅助方法
// =============================================================================

func (l *LocalVectorStore) embeddingMode() string {
	if l.embeddingEndpoint != "" {
		return "remote:" + l.embeddingEndpoint
	}
	return "local-hash"
}

func (l *LocalVectorStore) resolveCollectionName(name string) string {
	if strings.TrimSpace(name) != "" {
		return strings.TrimSpace(name)
	}
	l.mu.RLock()
	defer l.mu.RUnlock()
	return l.defaultCollection
}

func (l *LocalVectorStore) collectionLocked(name string, create bool) (*localCollection, error) {
	if name == "" {
		name = l.defaultCollection
	}
	if collection, exists := l.collections[name]; exists {
		if collection.Records == nil {
			collection.Records = make(map[string]*localVectorRecord)
		}
		if collection.Metric == "" {
			collection.Metric = l.metric
		}
		if collection.Dimension <= 0 {
			collection.Dimension = l.dimension
		}
		return collection, nil
	}
	if !create {
		return nil, fmt.Errorf("集合 %s 不存在", name)
	}

	collection := &localCollection{
		Name:      name,
		Dimension: l.dimension,
		Metric:    l.metric,
		Records:   make(map[string]*localVectorRecord),
	}
	l.collections[name] = collection
	return collection, nil
}

func (l *LocalVectorStore) upsertRecord(collectionName string, record *localVectorRecord) error {
	l.mu.Lock()
	defer l.mu.Unlock()

	collection, err := l.collectionLocked(collectionName, true)
	if err != nil {
		return err
	}
	if collection.Dimension > 0 && len(record.Vector) != collection.Dimension {
		return fmt.Errorf("向量维度 %d 与集合 %s 维度 %d 不一致", len(record.Vector), collection.Name, collection.Dimension)
	}

	now := time.Now().UTC()
	if existing, exists := collection.Records[record.ID]; exists && !existing.CreatedAt.IsZero() {
		record.CreatedAt = existing.CreatedAt
	}
	if record.CreatedAt.IsZero() {
		record.CreatedAt = now
	}
	record.UpdatedAt = now

	collection.Records[record.ID] = record
	return l.saveLocked()
}

func (l *LocalVectorStore) resolveEmbedding(text string, provided []float32) ([]float32, error) {
	if len(provided) > 0 {
		if len(provided) == l.GetEmbeddingDimension() {
			return append([]float32(nil), provided...), nil
		}
		log.Printf("[本地向量存储] 提供的向量维度 %d 与存储维度 %d 不一致，重新生成向量", len(provided), l.GetEmbeddingDimension())
	}
	return l.GenerateEmbedding(text)
}

func (l *LocalVectorStore) redactText(content *string) string {
	if content == nil || l.securityService == nil {
		if content == nil {
			return ""
		}
		return *content
	}
	isSensitive, _, summary := l.securityService.ScanContent(*content)
	if !isSensitive {
		return *content
	}
	log.Printf("[本地向量存储] ⚠️ 检测到敏感信息: %s", summary)
	redacted, _ := l.securityService.DetectAndRedact(*content)
	*content = redacted
	log.Printf("[本地向量存储] ✅ 已脱敏文本内容")
	return redacted
}

func (l *LocalVectorStore) normalizeOptions(options *models.SearchOptions) *models.SearchOptions {
	if options == nil {
		return &models.SearchOptions{Limit: localDefaultLimit}
	}
	copied := *options
	if copied.Limit <= 0 {
		copied.Limit = localDefaultLimit
	}
	if copied.Limit > localMaxLimit {
		copied.Limit = localMaxLimit
	}
	if options.ExtraFilters != nil {
		copied.ExtraFilters = make(map[string]interface{}, len(options.ExtraFilters))
		for key, value := range options.ExtraFilters {
			copied.ExtraFilters[key] = value
		}
	}
	return &copied
}

func (l *LocalVectorStore) hasRecordsLocked() bool {
	for _, collection := range l.collections {
		if len(collection.Records) > 0 {
			return true
		}
	}
	return false
}

func (l *LocalVectorStore) getVectorsByScope(ctx context.Context, collectionName, userID, sessionID, docID string) ([]*models.VectorRecord, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if strings.TrimSpace(userID) == "" {
		return nil, fmt.Errorf("user_id 不能为空")
	}
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.RLock()
	defer l.mu.RUnlock()

	collection, exists := l.collections[collectionName]
	if !exists {
		return []*models.VectorRecord{}, nil
	}

	records := make([]*models.VectorRecord, 0)
	for _, record := range collection.Records {
		if !localRecordScopeMatches(record, userID, sessionID, docID) {
			continue
		}
		records = append(records, localRecordToVectorRecord(collectionName, record))
	}

	sort.SliceStable(records, func(i, j int) bool {
		return records[i].CreatedAt.Before(records[j].CreatedAt)
	})
	return records, nil
}

func (l *LocalVectorStore) countVectorsByScope(ctx context.Context, collectionName, userID, sessionID, docID string) (int, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	if strings.TrimSpace(userID) == "" {
		return 0, fmt.Errorf("user_id 不能为空")
	}
	collectionName = l.resolveCollectionName(collectionName)

	l.mu.RLock()
	defer l.mu.RUnlock()

	collection, exists := l.collections[collectionName]
	if !exists {
		return 0, nil
	}

	count := 0
	for _, record := range collection.Records {
		if localRecordScopeMatches(record, userID, sessionID, docID) {
			count++
		}
	}
	return count, nil
}

// =============================================================================
// 记录与查询辅助函数
// =============================================================================

func (r *localVectorRecord) fields() map[string]interface{} {
	fields := make(map[string]interface{}, len(r.Metadata)+12)

	// 先写入元数据，再用可信字段覆盖，避免元数据伪造归属信息
	for key, value := range r.Metadata {
		fields[key] = value
	}

	fields["content"] = r.Content
	fields["session_id"] = r.SessionID
	fields["user_id"] = r.UserID
	fields["role"] = r.Role
	fields["content_type"] = r.ContentType
	fields["priority"] = r.Priority
	fields["kind"] = r.Kind
	// 与 JSON 序列化的远端存储保持一致，时间戳以 float64 返回
	fields["timestamp"] = float64(r.Timestamp)
	if r.Kind == localRecordKindMemory {
		fields["memory_id"] = r.ID
	} else {
		fields["message_id"] = r.ID
	}
	return fields
}

func (r *localVectorRecord) fieldValue(key string) (interface{}, bool) {
	switch key {
	case "id":
		return r.ID, true
	case "content":
		return r.Content, true
	case "session_id", "sessionId":
		return r.SessionID, true
	case "user_id", "userId":
		return r.UserID, true
	case "role":
		return r.Role, true
	case "content_type":
		return r.ContentType, true
	case "priority":
		return r.Priority, true
	case "kind":
		return r.Kind, true
	case "timestamp":
		return float64(r.Timestamp), true
	case "memory_id", "message_id":
		return r.ID, true
	}
	value, exists := r.Metadata[key]
	return value, exists
}

func localRecordMatches(record *localVectorRecord, options *models.SearchOptions) bool {
	if record == nil {
		return false
	}
	if options == nil {
		return true
	}
	if options.SessionID != "" && record.SessionID != options.SessionID {
		return false
	}
	if options.UserID != "" && record.UserID != options.UserID {
		return false
	}

	for key, expected := range options.ExtraFilters {
		if expected == nil {
			continue
		}
		switch {
		case strings.HasSuffix(key, "_ne"):
			field := strings.TrimSuffix(key, "_ne")
			value, exists := record.fieldValue(field)
			if exists && localValuesEqual(value, expected) {
				return false
			}
		case strings.HasSuffix(key, "_in"):
			field := strings.TrimSuffix(key, "_in")
			values, ok := localToStringSlice(expected)
			if !ok {
				return false
			}
			value, exists := record.fieldValue(field)
			if !exists || !localSliceContains(values, value) {
				return false
			}
		default:
			value, exists := record.fieldValue(key)
			if !exists || !localValuesEqual(value, expected) {
				return false
			}
		}
	}
	return true
}

func localRecordScopeMatches(record *localVectorRecord, userID, sessionID, docID string) bool {
	if record.UserID != userID {
		return false
	}
	if sessionID != "" && record.SessionID != sessionID {
		return false
	}
	if docID != "" {
		value, exists := record.Metadata["doc_id"]
		if !exists || localToString(value) != docID {
			return false
		}
	}
	return true
}

func localRecordToSearchResult(record *localVectorRecord, score float64) models.SearchResult {
	return models.SearchResult{
		ID:     record.ID,
		Score:  score,
		Fields: record.fields(),
	}
}

func localRecordToVectorRecord(collectionName string, record *localVectorRecord) *models.VectorRecord {
	return &models.VectorRecord{
		ID:             record.ID,
		CollectionName: collectionName,
		Vector:         append([]float32(nil), record.Vector...),
		Metadata:       copyLocalMetadata(record.Metadata),
		UserID:         record.UserID,
		CreatedAt:      record.CreatedAt,
	}
}

func validateLocalVectorUpdate(update models.VectorUpdateItem, dimension int) error {
	if strings.TrimSpace(update.ID) == "" {
		return fmt.Errorf("vector id 不能为空")
	}
	if len(update.Vector) == 0 {
		return fmt.Errorf("向量 %s 为空", update.ID)
	}
	if dimension > 0 && len(update.Vector) != dimension {
		return fmt.Errorf("向量 %s 维度为 %d, 期望 %d", update.ID, len(update.Vector), dimension)
	}
	if _, exists := update.Metadata["user_id"]; exists {
		return fmt.Errorf("向量 %s 的元数据不能修改 user_id", update.ID)
	}
	if _, exists := update.Metadata["session_id"]; exists {
		return fmt.Errorf("向量 %s 的元数据不能修改 session_id", update.ID)
	}
	return nil
}

func scoreLocalVectors(query, candidate []float32, metric string) float64 {
	switch normalizeLocalMetric(metric) {
	case "inner_product":
		return float64(dotLocalVectors(query, candidate))
	case "euclidean":
		distance := 0.0
		for i := range query {
			diff := float64(query[i] - candidate[i])
			distance += diff * diff
		}
		return 1 / (1 + math.Sqrt(distance))
	default:
		queryNorm := math.Sqrt(float64(dotLocalVectors(query, query)))
		candidateNorm := math.Sqrt(float64(dotLocalVectors(candidate, candidate)))
		if queryNorm == 0 || candidateNorm == 0 {
			return 0
		}
		return float64(dotLocalVectors(query, candidate)) / (queryNorm * candidateNorm)
	}
}

func dotLocalVectors(a, b []float32) float32 {
	length := len(a)
	if len(b) < length {
		length = len(b)
	}
	var sum float32
	for i := 0; i < length; i++ {
		sum += a[i] * b[i]
	}
	return sum
}

func normalizeLocalVector(vector []float32) {
	norm := 0.0
	for _, value := range vector {
		norm += float64(value) * float64(value)
	}
	if norm == 0 {
		return
	}
	norm = math.Sqrt(norm)
	for i := range vector {
		vector[i] = float32(float64(vector[i]) / norm)
	}
}

func normalizeLocalMetric(metric string) string {
	switch strings.ToLower(strings.TrimSpace(metric)) {
	case "", "cosine", "cosine_similarity":
		return "cosine"
	case "inner_product", "innerproduct", "ip", "dot", "dot_product":
		return "inner_product"
	case "euclidean", "l2", "euclid":
		return "euclidean"
	default:
		return "cosine"
	}
}

// tokenizeLocalText 将文本切分为可用于哈希的词元
// 拉丁文本按单词切分，CJK 文本按字二元组切分，保证中文也能产生有效相似度
func tokenizeLocalText(text string) []string {
	tokens := make([]string, 0, len(text)/2)
	word := make([]rune, 0, 16)
	cjk := make([]rune, 0, 16)

	flushWord := func() {
		if len(word) > 0 {
			tokens = append(tokens, string(word))
			word = word[:0]
		}
	}
	flushCJK := func() {
		if len(cjk) == 0 {
			return
		}
		if len(cjk) == 1 {
			tokens = append(tokens, string(cjk))
		} else {
			for i := 0; i+1 < len(cjk); i++ {
				tokens = append(tokens, string(cjk[i:i+2]))
			}
		}
		cjk = cjk[:0]
	}

	for _, r := range strings.ToLower(text) {
		switch {
		case unicode.Is(unicode.Han, r), unicode.Is(unicode.Hiragana, r), unicode.Is(unicode.Katakana, r), unicode.Is(unicode.Hangul, r):
			flushWord()
			cjk = append(cjk, r)
		case unicode.IsLetter(r), unicode.IsDigit(r):
			flushCJK()
			word = append(word, r)
		default:
			flushWord()
			flushCJK()
		}
	}
	flushWord()
	flushCJK()

	return tokens
}

// parseLocalFilter 解析过滤字符串
// 支持 JSON 对象（{"session_id":"s1"}）与 key=value 形式（session_id="s1" AND user_id="u1"）
func parseLocalFilter(filter string) (map[string]interface{}, error) {
	filter = strings.TrimSpace(filter)
	if filter == "" {
		return map[string]interface{}{}, nil
	}

	if strings.HasPrefix(filter, "{") {
		var parsed map[string]interface{}
		if err := json.Unmarshal([]byte(filter), &parsed); err != nil {
			return nil, fmt.Errorf("解析过滤条件失败: %w", err)
		}
		return parsed, nil
	}

	conditions := make(map[string]interface{})
	normalized := strings.ReplaceAll(filter, " AND ", ",")
	normalized = strings.ReplaceAll(normalized, " and ", ",")
	for _, part := range strings.Split(normalized, ",") {
		part = strings.TrimSpace(part)
		if part == "" {
			continue
		}
		key, rawValue, found := strings.Cut(part, "=")
		if !found {
			return nil, fmt.Errorf("无法解析过滤条件: %s", part)
		}
		key = strings.TrimSpace(key)
		if key == "" {
			return nil, fmt.Errorf("过滤条件缺少字段名: %s", part)
		}
		rawValue = strings.TrimSpace(rawValue)
		quoted := strings.HasPrefix(rawValue, `"`) || strings.HasPrefix(rawValue, `'`)
		value := strings.Trim(rawValue, `"'`)

		if quoted {
			conditions[key] = value
		} else {
			conditions[key] = parseLocalScalar(value)
		}
	}
	return conditions, nil
}

func parseLocalScalar(value string) interface{} {
	switch strings.ToLower(value) {
	case "true":
		return true
	case "false":
		return false
	}
	if number, err := strconv.ParseFloat(value, 64); err == nil {
		return number
	}
	return value
}

func isOllamaEmbeddingEndpoint(endpoint string) bool {
	lowered := strings.ToLower(endpoint)
	return strings.Contains(lowered, "/api/embeddings") || strings.Contains(lowered, "/api/embed")
}

func firstNonEmptyString(values ...string) string {
	for _, value := range values {
		if trimmed := strings.TrimSpace(value); trimmed != "" {
			return trimmed
		}
	}
	return ""
}

func parseLocalBool(value interface{}, fallback bool) bool {
	switch typed := value.(type) {
	case bool:
		return typed
	case string:
		switch strings.ToLower(strings.TrimSpace(typed)) {
		case "1", "true", "yes", "on":
			return true
		case "0", "false", "no", "off":
			return false
		}
	case float64:
		return typed != 0
	case int:
		return typed != 0
	}
	return fallback
}

func copyLocalMetadata(metadata map[string]interface{}) map[string]interface{} {
	if metadata == nil {
		return make(map[string]interface{})
	}
	copied := make(map[string]interface{}, len(metadata))
	for key, value := range metadata {
		copied[key] = value
	}
	return copied
}

func mergeLocalMetadata(base map[string]interface{}, extra map[string]interface{}) map[string]interface{} {
	merged := copyLocalMetadata(base)
	for key, value := range extra {
		if _, exists := merged[key]; exists {
			continue
		}
		merged[key] = value
	}
	return merged
}

func enhancedMemoryMetadata(memory *models.EnhancedMemory) map[string]interface{} {
	metadata := make(map[string]interface{})
	if len(memory.SemanticTags) > 0 {
		metadata["semantic_tags"] = memory.SemanticTags
	}
	if len(memory.ConceptEntities) > 0 {
		metadata["concept_entities"] = memory.ConceptEntities
	}
	if len(memory.RelatedConcepts) > 0 {
		metadata["related_concepts"] = memory.RelatedConcepts
	}
	if memory.ImportanceScore != 0 {
		metadata["importance_score"] = memory.ImportanceScore
	}
	if memory.RelevanceScore != 0 {
		metadata["relevance_score"] = memory.RelevanceScore
	}
	if memory.ContextSummary != "" {
		metadata["context_summary"] = memory.ContextSummary
	}
	if len(memory.TechStack) > 0 {
		metadata["tech_stack"] = memory.TechStack
	}
	if memory.ProjectContext != "" {
		metadata["project_context"] = memory.ProjectContext
	}
	if memory.EventType != "" {
		metadata["event_type"] = memory.EventType
	}
	if len(memory.MultiDimMetadata) > 0 {
		metadata["multi_dim_metadata"] = memory.MultiDimMetadata
	}
	return metadata
}

func enhancedMessageMetadata(message *models.EnhancedMessage) map[string]interface{} {
	metadata := make(map[string]interface{})
	if len(message.SemanticTags) > 0 {
		metadata["semantic_tags"] = message.SemanticTags
	}
	if len(message.ConceptEntities) > 0 {
		metadata["concept_entities"] = message.ConceptEntities
	}
	if len(message.RelatedConcepts) > 0 {
		metadata["related_concepts"] = message.RelatedConcepts
	}
	if message.ImportanceScore != 0 {
		metadata["importance_score"] = message.ImportanceScore
	}
	if message.RelevanceScore != 0 {
		metadata["relevance_score"] = message.RelevanceScore
	}
	if message.ContextSummary != "" {
		metadata["context_summary"] = message.ContextSummary
	}
	if len(message.TechStack) > 0 {
		metadata["tech_stack"] = message.TechStack
	}
	if message.ProjectContext != "" {
		metadata["project_context"] = message.ProjectContext
	}
	if message.EventType != "" {
		metadata["event_type"] = message.EventType
	}
	if len(message.MultiDimMetadata) > 0 {
		metadata["multi_dim_metadata"] = message.MultiDimMetadata
	}
	return metadata
}

func localValuesEqual(a, b interface{}) bool {
	if aNumber, ok := localToFloat(a); ok {
		if bNumber, ok := localToFloat(b); ok {
			return aNumber == bNumber
		}
	}

	switch typed := a.(type) {
	case string:
		return typed == localToString(b)
	case bool:
		return typed == parseLocalBool(b, !typed)
	case []string:
		values, ok := localToStringSlice(b)
		if !ok || len(values) != len(typed) {
			return false
		}
		for i := range typed {
			if typed[i] != values[i] {
				return false
			}
		}
		return true
	}

	return fmt.Sprint(a) == fmt.Sprint(b)
}

func localToFloat(value interface{}) (float64, bool) {
	switch typed := value.(type) {
	case float64:
		return typed, true
	case float32:
		return float64(typed), true
	case int:
		return float64(typed), true
	case int32:
		return float64(typed), true
	case int64:
		return float64(typed), true
	case json.Number:
		number, err := typed.Float64()
		return number, err == nil
	}
	return 0, false
}

func localToString(value interface{}) string {
	if value == nil {
		return ""
	}
	if text, ok := value.(string); ok {
		return text
	}
	return fmt.Sprint(value)
}

func localToStringSlice(value interface{}) ([]string, bool) {
	switch typed := value.(type) {
	case []string:
		return typed, true
	case []interface{}:
		values := make([]string, 0, len(typed))
		for _, item := range typed {
			values = append(values, localToString(item))
		}
		return values, true
	case string:
		return []string{typed}, true
	}
	return nil, false
}

func localSliceContains(values []string, candidate interface{}) bool {
	target := localToString(candidate)
	for _, value := range values {
		if value == target {
			return true
		}
	}
	return false
}
