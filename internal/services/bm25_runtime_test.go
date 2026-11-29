package services

import (
	"context"
	"testing"

	"github.com/contextkeeper/service/internal/config"
	"github.com/contextkeeper/service/internal/engines"
	"github.com/contextkeeper/service/internal/engines/bm25"
	"github.com/contextkeeper/service/internal/models"
	"github.com/contextkeeper/service/internal/store"
)

func TestBM25WriteAndRetrieverShareIndexWhenLLMDisabled(t *testing.T) {
	t.Setenv("LLM_DRIVEN_ENABLED", "false")
	index := bm25.NewIndex()
	impl := engines.NewMultiDimensionalRetriever(nil, nil, nil)
	impl.SetBM25Index(index)
	adapter := &MultiDimensionalRetrieverAdapter{Impl: impl}
	service := NewLLMDrivenContextServiceWithEngines(nil, map[string]interface{}{
		"bm25_index":      index,
		"multi_retriever": adapter,
	})

	doc := bm25.Document{
		DocID: "doc-main-chain", UserID: "user-a", TenantID: "tenant-a",
		WorkspaceID: "workspace-a", SessionID: "session-a",
		Content: "agent memory poisoning delayed trigger retrieval evidence",
	}
	if !service.UpsertBM25Document(doc) {
		t.Fatal("BM25 write should succeed even when LLM features are disabled")
	}
	if service.BM25Index() != adapter.Impl.BM25Index() {
		t.Fatal("write and retrieval must use the same BM25 index instance")
	}
	got := service.BM25Index().Search(context.Background(), bm25.SearchRequest{
		Query: "memory poisoning delayed trigger", TenantID: "tenant-a", WorkspaceID: "workspace-a", Limit: 5,
	})
	if len(got) != 1 || got[0].DocID != doc.DocID {
		t.Fatalf("BM25 search results = %#v, want newly indexed document", got)
	}
}

func TestAgentMemoryDeterministicStoreBypassesLegacyLLMStorage(t *testing.T) {
	vectorStore := &unlearningTestVectorStore{}
	sessionStore, err := store.NewSessionStore(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	if err := sessionStore.EnsureSessionOwner("agent-session", "agent-user"); err != nil {
		t.Fatal(err)
	}
	base := NewContextService(nil, sessionStore, &config.Config{EnableMultiDimensionalStorage: true})
	base.SetVectorStore(vectorStore)
	service := NewLLMDrivenContextServiceWithEngines(base, nil)
	metadata := map[string]interface{}{"user_id": "agent-user", "doc_id": "deterministic-doc"}
	if _, err := service.StoreContextDeterministic(context.Background(), models.StoreContextRequest{SessionID: "agent-session", Content: "approved agent event", UserID: "agent-user", Metadata: metadata}); err != nil {
		t.Fatalf("deterministic store failed: %v", err)
	}
	if _, err := sessionStore.GetSession("agent-session"); err != nil {
		t.Fatalf("deterministic write did not update session store: %v", err)
	}
}
