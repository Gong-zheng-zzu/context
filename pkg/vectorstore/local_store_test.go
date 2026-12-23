package vectorstore

import (
	"context"
	"os"
	"path/filepath"
	"testing"

	"github.com/contextkeeper/service/internal/models"
)

const localTestCollection = "local_test_collection"

func newTestLocalStore(t *testing.T) *LocalVectorStore {
	t.Helper()

	t.Setenv("VECTOR_DB_COLLECTION", "")
	t.Setenv("LOCAL_VECTOR_COLLECTION", "")
	t.Setenv("LOCAL_VECTOR_DIR", t.TempDir())
	t.Setenv("LOCAL_VECTOR_DIMENSION", "128")
	t.Setenv("LOCAL_VECTOR_METRIC", "")
	t.Setenv("LOCAL_VECTOR_PERSIST", "")
	t.Setenv("OLLAMA_HOST", "")
	t.Setenv("EMBEDDING_API_URL", "")

	store, err := NewLocalVectorStore(&models.VectorStoreConfig{
		Provider: string(models.VectorStoreTypeLocal),
		EmbeddingConfig: &models.EmbeddingConfig{
			Dimension: 128,
		},
		DatabaseConfig: &models.DatabaseConfig{
			Collection: localTestCollection,
			Metric:     "cosine",
		},
		DefaultCollection:   localTestCollection,
		SimilarityThreshold: 0.1,
	})
	if err != nil {
		t.Fatalf("create local store: %v", err)
	}
	return store
}

func TestLocalVectorStoreSearchByTextUsesLocalEmbedding(t *testing.T) {
	store := newTestLocalStore(t)
	ctx := context.Background()

	memories := []*models.Memory{
		{
			ID:        "memory-1",
			SessionID: "session-1",
			UserID:    "user-1",
			Content:   "Go 语言并发编程使用 goroutine 和 channel 进行调度",
			Timestamp: 1700000000,
			Priority:  "P1",
		},
		{
			ID:        "memory-2",
			SessionID: "session-1",
			UserID:    "user-2",
			Content:   "今天的晚餐是番茄炒蛋和米饭",
			Timestamp: 1700000100,
			Priority:  "P2",
		},
	}
	for _, memory := range memories {
		if err := store.StoreMemory(memory); err != nil {
			t.Fatalf("store memory %s: %v", memory.ID, err)
		}
	}

	results, err := store.SearchByText(ctx, "goroutine channel 并发", &models.SearchOptions{
		Limit:  5,
		UserID: "user-1",
	})
	if err != nil {
		t.Fatalf("search by text: %v", err)
	}
	if len(results) != 1 {
		t.Fatalf("expected 1 result for user-1, got %d", len(results))
	}
	if results[0].ID != "memory-1" {
		t.Fatalf("expected memory-1, got %s", results[0].ID)
	}
	if content, _ := results[0].Fields["content"].(string); content != memories[0].Content {
		t.Fatalf("unexpected content field: %q", content)
	}
	if userID, _ := results[0].Fields["user_id"].(string); userID != "user-1" {
		t.Fatalf("unexpected user_id field: %q", userID)
	}
	if timestamp, ok := results[0].Fields["timestamp"].(float64); !ok || timestamp != 1700000000 {
		t.Fatalf("unexpected timestamp field: %v", results[0].Fields["timestamp"])
	}
}

func TestLocalVectorStorePersistsAcrossInstances(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("VECTOR_DB_COLLECTION", "")
	t.Setenv("LOCAL_VECTOR_COLLECTION", "")
	t.Setenv("LOCAL_VECTOR_DIR", dir)
	t.Setenv("LOCAL_VECTOR_DIMENSION", "128")
	t.Setenv("OLLAMA_HOST", "")
	t.Setenv("EMBEDDING_API_URL", "")

	config := &models.VectorStoreConfig{
		Provider:          string(models.VectorStoreTypeLocal),
		EmbeddingConfig:   &models.EmbeddingConfig{Dimension: 128},
		DatabaseConfig:    &models.DatabaseConfig{Collection: localTestCollection},
		DefaultCollection: localTestCollection,
	}

	first, err := NewLocalVectorStore(config)
	if err != nil {
		t.Fatalf("create first store: %v", err)
	}
	if err := first.StoreMemory(&models.Memory{
		ID:        "persisted-memory",
		SessionID: "session-1",
		UserID:    "user-1",
		Content:   "需要在重启后仍然可以检索的记忆",
		Timestamp: 1700000200,
	}); err != nil {
		t.Fatalf("store memory: %v", err)
	}
	if _, err := os.Stat(filepath.Join(dir, localSnapshotFileName)); err != nil {
		t.Fatalf("expected snapshot file: %v", err)
	}

	second, err := NewLocalVectorStore(config)
	if err != nil {
		t.Fatalf("create second store: %v", err)
	}

	record, err := second.GetVectorByID(context.Background(), localTestCollection, "persisted-memory")
	if err != nil {
		t.Fatalf("get persisted vector: %v", err)
	}
	if len(record.Vector) != 128 {
		t.Fatalf("unexpected vector dimension: %d", len(record.Vector))
	}
	if record.UserID != "user-1" {
		t.Fatalf("unexpected user id: %s", record.UserID)
	}

	count, err := second.CountVectorsByUserID(context.Background(), localTestCollection, "user-1")
	if err != nil {
		t.Fatalf("count vectors: %v", err)
	}
	if count != 1 {
		t.Fatalf("expected 1 persisted vector, got %d", count)
	}
}

func TestLocalVectorStoreCollectionManagement(t *testing.T) {
	store := newTestLocalStore(t)
	ctx := context.Background()

	exists, err := store.CollectionExists("secondary")
	if err != nil {
		t.Fatalf("check collection: %v", err)
	}
	if exists {
		t.Fatal("secondary collection should not exist yet")
	}

	if err := store.CreateCollection("secondary", &models.CollectionConfig{Dimension: 128, Metric: "inner_product"}); err != nil {
		t.Fatalf("create collection: %v", err)
	}
	if err := store.CreateCollection("secondary", nil); err == nil {
		t.Fatal("expected duplicate collection creation to fail")
	}

	exists, err = store.CollectionExists("secondary")
	if err != nil || !exists {
		t.Fatalf("secondary collection should exist: exists=%v err=%v", exists, err)
	}

	if err := store.EnsureCollection("secondary"); err != nil {
		t.Fatalf("ensure existing collection: %v", err)
	}

	if err := store.DeleteCollection("secondary"); err != nil {
		t.Fatalf("delete collection: %v", err)
	}
	exists, err = store.CollectionExists("secondary")
	if err != nil || exists {
		t.Fatalf("secondary collection should be deleted: exists=%v err=%v", exists, err)
	}

	// 默认集合由构造过程保证存在
	if err := store.EnsureCollection(""); err != nil {
		t.Fatalf("ensure default collection: %v", err)
	}
	if results, err := store.SearchByVectorInCollection(ctx, "", make([]float32, 128), nil); err != nil || len(results) != 0 {
		t.Fatalf("search empty collection: results=%d err=%v", len(results), err)
	}
}

func TestLocalVectorStoreVectorUpdater(t *testing.T) {
	store := newTestLocalStore(t)
	ctx := context.Background()

	if err := store.StoreMemory(&models.Memory{
		ID: "update-1", SessionID: "session-9", UserID: "user-9", Content: "第一条记忆", Timestamp: 1700000300,
	}); err != nil {
		t.Fatalf("store memory: %v", err)
	}
	if err := store.StoreMemory(&models.Memory{
		ID: "update-2", SessionID: "session-9", UserID: "user-9", Content: "第二条记忆", Timestamp: 1700000400,
	}); err != nil {
		t.Fatalf("store memory: %v", err)
	}
	if err := store.StoreMessage(&models.Message{
		ID: "update-3", SessionID: "session-9", UserID: "user-8", Role: "user", Content: "另一位用户的消息", Timestamp: 1700000500,
	}); err != nil {
		t.Fatalf("store message: %v", err)
	}

	count, err := store.CountVectorsByUserID(ctx, localTestCollection, "user-9")
	if err != nil || count != 2 {
		t.Fatalf("expected 2 vectors for user-9, got %d (err=%v)", count, err)
	}

	newVector := make([]float32, 128)
	newVector[0] = 1
	if err := store.UpdateVector(ctx, &models.VectorUpdateRequest{
		ID:             "update-1",
		CollectionName: localTestCollection,
		NewVector:      newVector,
		Metadata:       map[string]interface{}{"flagged": true},
	}); err != nil {
		t.Fatalf("update vector: %v", err)
	}

	record, err := store.GetVectorByID(ctx, localTestCollection, "update-1")
	if err != nil {
		t.Fatalf("get updated vector: %v", err)
	}
	if len(record.Vector) != 128 || record.Vector[0] != 1 {
		t.Fatalf("vector was not updated: %v", record.Vector[:2])
	}
	if flagged, _ := record.Metadata["flagged"].(bool); !flagged {
		t.Fatal("metadata was not updated")
	}

	if err := store.UpdateVector(ctx, &models.VectorUpdateRequest{
		ID:             "update-1",
		CollectionName: localTestCollection,
		NewVector:      newVector,
		Metadata:       map[string]interface{}{"user_id": "attacker"},
	}); err == nil {
		t.Fatal("expected metadata ownership change to be rejected")
	}

	deleted, err := store.DeleteVectorsByUserAndSessionID(ctx, localTestCollection, "user-9", "session-9")
	if err != nil {
		t.Fatalf("delete session vectors: %v", err)
	}
	if deleted != 2 {
		t.Fatalf("expected 2 deleted vectors, got %d", deleted)
	}

	count, err = store.CountVectorsByUserID(ctx, localTestCollection, "user-9")
	if err != nil || count != 0 {
		t.Fatalf("expected 0 vectors for user-9, got %d (err=%v)", count, err)
	}

	if err := store.DeleteVectors(ctx, localTestCollection, []string{"update-3"}); err != nil {
		t.Fatalf("delete vectors: %v", err)
	}
	count, err = store.CountVectorsByUserID(ctx, localTestCollection, "user-8")
	if err != nil || count != 0 {
		t.Fatalf("expected 0 vectors for user-8, got %d (err=%v)", count, err)
	}
}

func TestLocalVectorStoreFiltersAndLookups(t *testing.T) {
	store := newTestLocalStore(t)
	ctx := context.Background()

	if err := store.StoreMemory(&models.Memory{
		ID: "filter-1", SessionID: "session-a", UserID: "user-a", Content: "会话A的用户A记忆", Timestamp: 1700000600,
	}); err != nil {
		t.Fatalf("store memory: %v", err)
	}
	if err := store.StoreMemory(&models.Memory{
		ID: "filter-2", SessionID: "session-a", UserID: "user-b", Content: "会话A的用户B记忆", Timestamp: 1700000700,
	}); err != nil {
		t.Fatalf("store memory: %v", err)
	}

	memoryCount, err := store.CountMemories("session-a")
	if err != nil || memoryCount != 2 {
		t.Fatalf("expected 2 memories in session-a, got %d (err=%v)", memoryCount, err)
	}

	query := make([]float32, 128)
	query[0] = 1

	excluding, err := store.SearchByVector(ctx, query, &models.SearchOptions{
		Limit:        10,
		ExtraFilters: map[string]interface{}{"user_id_ne": "user-a"},
	})
	if err != nil {
		t.Fatalf("search excluding user-a: %v", err)
	}
	if len(excluding) != 1 || excluding[0].ID != "filter-2" {
		t.Fatalf("unexpected exclusion results: %+v", excluding)
	}

	byFilter, err := store.SearchByFilter(ctx, `session_id="session-a"`, &models.SearchOptions{Limit: 10})
	if err != nil {
		t.Fatalf("search by filter: %v", err)
	}
	if len(byFilter) != 2 {
		t.Fatalf("expected 2 filtered results, got %d", len(byFilter))
	}

	byID, err := store.SearchByID(ctx, "filter-1", &models.SearchOptions{Limit: 10})
	if err != nil {
		t.Fatalf("search by id: %v", err)
	}
	if len(byID) != 1 || byID[0].Score != 1.0 {
		t.Fatalf("unexpected id search result: %+v", byID)
	}

	missing, err := store.SearchByID(ctx, "missing-id", &models.SearchOptions{Limit: 10})
	if err != nil {
		t.Fatalf("search missing id: %v", err)
	}
	if len(missing) != 0 {
		t.Fatalf("expected no result for missing id, got %d", len(missing))
	}

	if err := store.StoreUserInfo(&models.UserInfo{UserID: "user-a"}); err != nil {
		t.Fatalf("store user info: %v", err)
	}
	exists, err := store.CheckUserExists("user-a")
	if err != nil || !exists {
		t.Fatalf("user-a should exist: exists=%v err=%v", exists, err)
	}
	userInfo, err := store.GetUserInfo("user-a")
	if err != nil {
		t.Fatalf("get user info: %v", err)
	}
	if userInfo.CreatedAt == "" || userInfo.UpdatedAt == "" {
		t.Fatalf("expected timestamps on user info: %+v", userInfo)
	}
}

func TestLocalVectorStoreStoresEnhancedMemory(t *testing.T) {
	store := newTestLocalStore(t)

	enhanced := &models.EnhancedMemory{
		Memory: &models.Memory{
			ID:        "enhanced-1",
			SessionID: "session-e",
			UserID:    "user-e",
			Content:   "增强记忆包含语义标签",
			Timestamp: 1700000800,
		},
		SemanticTags:    []string{"golang", "vector"},
		ImportanceScore: 0.9,
	}
	if err := store.StoreEnhancedMemory(enhanced); err != nil {
		t.Fatalf("store enhanced memory: %v", err)
	}
	if enhanced.Memory.ID != "enhanced-1" {
		t.Fatalf("unexpected memory id: %s", enhanced.Memory.ID)
	}

	results, err := store.SearchByText(context.Background(), "语义标签", &models.SearchOptions{Limit: 5})
	if err != nil {
		t.Fatalf("search enhanced memory: %v", err)
	}
	if len(results) != 1 {
		t.Fatalf("expected 1 enhanced result, got %d", len(results))
	}
	tags, ok := results[0].Fields["semantic_tags"].([]string)
	if !ok || len(tags) != 2 {
		t.Fatalf("unexpected semantic tags field: %v", results[0].Fields["semantic_tags"])
	}
}

func TestLocalVectorStoreFactoryCreatesInstance(t *testing.T) {
	t.Setenv("VECTOR_STORE_TYPE", "local")
	t.Setenv("VECTOR_DB_COLLECTION", "")
	t.Setenv("LOCAL_VECTOR_COLLECTION", "factory_collection")
	t.Setenv("LOCAL_VECTOR_DIR", t.TempDir())
	t.Setenv("LOCAL_VECTOR_DIMENSION", "128")
	t.Setenv("OLLAMA_HOST", "")
	t.Setenv("EMBEDDING_API_URL", "")

	if got := GetVectorStoreTypeFromEnv(); got != models.VectorStoreTypeLocal {
		t.Fatalf("expected local store type, got %s", got)
	}

	config, err := LoadConfigFromEnv(models.VectorStoreTypeLocal)
	if err != nil {
		t.Fatalf("load local config: %v", err)
	}
	if config.DefaultCollection != "factory_collection" {
		t.Fatalf("unexpected collection: %s", config.DefaultCollection)
	}

	factory := NewVectorStoreFactory()
	factory.RegisterConfig(models.VectorStoreTypeLocal, config)

	store, err := factory.CreateVectorStore(models.VectorStoreTypeLocal)
	if err != nil {
		t.Fatalf("create local store from factory: %v", err)
	}
	if store.GetProvider() != models.VectorStoreTypeLocal {
		t.Fatalf("unexpected provider: %s", store.GetProvider())
	}
	if _, ok := store.(*LocalVectorStore); !ok {
		t.Fatalf("unexpected store implementation: %T", store)
	}
}
