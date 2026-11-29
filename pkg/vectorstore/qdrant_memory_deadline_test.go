package vectorstore

import (
	"context"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/contextkeeper/service/internal/models"
)

func TestQdrantMemoryWriteHonorsDeadlineAndReusesApprovedEmbedding(t *testing.T) {
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/embeddings" {
			calls.Add(1)
			select {
			case <-r.Context().Done():
			case <-time.After(time.Second):
			}
			return
		}
		if r.URL.Query().Get("wait") != "true" {
			t.Error("write was acknowledged before indexing")
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"result":{"status":"completed"}}`))
	}))
	defer server.Close()
	q := newQdrantTestStore(server.URL)
	q.config = &models.VectorStoreConfig{EmbeddingConfig: &models.EmbeddingConfig{APIEndpoint: server.URL + "/embeddings", Model: "test", Dimension: 2}}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Millisecond)
	defer cancel()
	start := time.Now()
	err := q.StoreMemoryContext(ctx, &models.Memory{ID: "id", UserID: "user", SessionID: "session", Content: "approved synthetic facts"})
	if err == nil || time.Since(start) > 300*time.Millisecond {
		t.Fatalf("unbounded embedding write: %v %v", err, time.Since(start))
	}
	calls.Store(0)
	if err = q.StoreMemoryContext(context.Background(), &models.Memory{ID: "id", UserID: "user", SessionID: "session", Content: "approved synthetic facts", Vector: []float32{.1, .2}}); err != nil {
		t.Fatal(err)
	}
	if calls.Load() != 0 {
		t.Fatal("embedding generated twice for the same approved memory")
	}
}
