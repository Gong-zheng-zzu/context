package engines

import (
	"context"
	"sync"
	"testing"
	"time"

	"github.com/contextkeeper/service/internal/engines/bm25"
	"github.com/contextkeeper/service/internal/models"
)

func TestDefaultVectorTimeoutIsBoundedAndConfigurable(t *testing.T) {
	t.Setenv("RETRIEVAL_VECTOR_TIMEOUT_SECONDS", "")
	if got := getDefaultMultiDimensionalConfig().VectorTimeout; got != 2 {
		t.Fatalf("default vector timeout = %d, want 2 seconds", got)
	}

	t.Setenv("RETRIEVAL_VECTOR_TIMEOUT_SECONDS", "1")
	if got := getDefaultMultiDimensionalConfig().VectorTimeout; got != 1 {
		t.Fatalf("configured vector timeout = %d, want 1 second", got)
	}

	t.Setenv("RETRIEVAL_VECTOR_TIMEOUT_SECONDS", "0")
	if got := getDefaultMultiDimensionalConfig().VectorTimeout; got != 2 {
		t.Fatalf("invalid vector timeout = %d, want safe default 2 seconds", got)
	}
}

type recordingTimelineStore struct {
	delay time.Duration
	mu    sync.Mutex
	req   *models.TimelineSearchRequest
}

func (s *recordingTimelineStore) SearchByQuery(_ context.Context, req *models.TimelineSearchRequest) ([]*models.TimelineEvent, error) {
	time.Sleep(s.delay)
	s.mu.Lock()
	copy := *req
	s.req = &copy
	s.mu.Unlock()
	return []*models.TimelineEvent{{ID: "timeline-1", Title: "timeline"}}, nil
}

func (s *recordingTimelineStore) SearchByID(context.Context, string) (*models.TimelineEvent, error) {
	return nil, nil
}

type recordingKnowledgeStore struct {
	delay time.Duration
	mu    sync.Mutex
	req   KnowledgeSearchRequest
}

func (s *recordingKnowledgeStore) SearchByQuery(_ context.Context, req KnowledgeSearchRequest) ([]*models.KnowledgeNode, error) {
	time.Sleep(s.delay)
	s.mu.Lock()
	s.req = req
	s.mu.Unlock()
	return []*models.KnowledgeNode{{ID: "knowledge-1", Name: "knowledge"}}, nil
}

type recordingVectorStore struct {
	delay     time.Duration
	mu        sync.Mutex
	query     string
	limit     int
	userID    string
	sessionID string
}

func (s *recordingVectorStore) SearchByQuery(ctx context.Context, query string, limit int) ([]*models.VectorMatch, error) {
	time.Sleep(s.delay)
	s.mu.Lock()
	s.query, s.limit = query, limit
	s.userID, _ = ctx.Value("user_id").(string)
	s.sessionID, _ = ctx.Value("session_id").(string)
	s.mu.Unlock()
	return []*models.VectorMatch{{ID: "vector-1", Content: "vector", Score: 0.9}}, nil
}

func TestParallelRetrieveReportsWallClockDurationAndPreservesScope(t *testing.T) {
	// Leave enough headroom for scheduler and container jitter while keeping
	// the sequential three-source path distinguishable from the parallel path.
	const delay = 100 * time.Millisecond
	timeline := &recordingTimelineStore{delay: delay}
	knowledge := &recordingKnowledgeStore{delay: delay}
	vector := &recordingVectorStore{delay: delay}
	retriever := NewMultiDimensionalRetriever(timeline, knowledge, vector)

	results, err := retriever.ParallelRetrieve(context.Background(), &models.MultiDimensionalQuery{
		TimelineQueries:  []string{"timeline query"},
		KnowledgeQueries: []string{"knowledge query"},
		VectorQueries:    []string{"vector query"},
		KeyConcepts:      []string{"blood pressure"},
		UserID:           "user-1",
		SessionID:        "session-1",
		WorkspaceID:      "workspace-1",
	})
	if err != nil {
		t.Fatalf("ParallelRetrieve() error = %v", err)
	}

	if results.TimelineCount != 1 || results.KnowledgeCount != 1 || results.VectorCount != 1 {
		t.Fatalf("source counts = timeline:%d knowledge:%d vector:%d, want 1 each", results.TimelineCount, results.KnowledgeCount, results.VectorCount)
	}
	if got, want := results.SourceStatuses, map[string]string{"timeline": "success", "knowledge": "success", "vector": "success"}; !mapsEqual(got, want) {
		t.Fatalf("source statuses = %#v, want %#v", got, want)
	}
	if results.RetrievalTime < int64((delay/2).Milliseconds()) || results.RetrievalTime >= int64((delay*2).Milliseconds()) {
		t.Fatalf("RetrievalTime = %dms, want parallel wall-clock duration below %dms", results.RetrievalTime, (delay * 2).Milliseconds())
	}
	if results.TimelineLatencyMs < int64(delay.Milliseconds()) || results.KnowledgeLatencyMs < int64(delay.Milliseconds()) || results.VectorLatencyMs < int64(delay.Milliseconds()) {
		t.Fatalf("per-source latency = timeline:%d knowledge:%d vector:%d, want each >= %dms", results.TimelineLatencyMs, results.KnowledgeLatencyMs, results.VectorLatencyMs, delay.Milliseconds())
	}

	timeline.mu.Lock()
	timelineRequest := timeline.req
	timeline.mu.Unlock()
	if timelineRequest == nil || timelineRequest.UserID != "user-1" || timelineRequest.SessionID != "session-1" || timelineRequest.WorkspaceID != "workspace-1" {
		t.Fatalf("timeline scope = %#v, want user/session/workspace propagation", timelineRequest)
	}
	knowledge.mu.Lock()
	knowledgeRequest := knowledge.req
	knowledge.mu.Unlock()
	if knowledgeRequest.UserID != "user-1" || knowledgeRequest.SessionID != "session-1" || knowledgeRequest.WorkspaceID != "workspace-1" {
		t.Fatalf("knowledge scope = %#v, want user/session/workspace propagation", knowledgeRequest)
	}
	vector.mu.Lock()
	vectorQuery, vectorLimit, vectorUserID := vector.query, vector.limit, vector.userID
	vector.mu.Unlock()
	if vectorQuery != "vector query" || vectorLimit != retriever.config.VectorMaxResults {
		t.Fatalf("vector call = query:%q limit:%d, want configured query and limit", vectorQuery, vectorLimit)
	}
	if vectorUserID != "user-1" {
		t.Fatalf("vector user_id = %q, want query tenant propagated to context", vectorUserID)
	}
	vector.mu.Lock()
	vectorSessionID := vector.sessionID
	vector.mu.Unlock()
	if vectorSessionID != "session-1" {
		t.Fatalf("vector session_id = %q, want query session propagated to context", vectorSessionID)
	}
}

func TestParallelRetrievePreservesAuthenticatedContextTenant(t *testing.T) {
	timeline := &recordingTimelineStore{}
	knowledge := &recordingKnowledgeStore{}
	vector := &recordingVectorStore{}
	retriever := NewMultiDimensionalRetriever(timeline, knowledge, vector)
	ctx := context.WithValue(context.Background(), "user_id", "authenticated-user")

	_, err := retriever.ParallelRetrieve(ctx, &models.MultiDimensionalQuery{
		TimelineQueries:  []string{"timeline query"},
		KnowledgeQueries: []string{"knowledge query"},
		VectorQueries:    []string{"vector query"},
		UserID:           "query-user-should-not-override",
		SessionID:        "session-1",
		WorkspaceID:      "workspace-1",
	})
	if err != nil {
		t.Fatalf("ParallelRetrieve() error = %v", err)
	}

	vector.mu.Lock()
	got := vector.userID
	vector.mu.Unlock()
	if got != "authenticated-user" {
		t.Fatalf("vector user_id = %q, want authenticated context tenant", got)
	}
	timeline.mu.Lock()
	timelineUserID := timeline.req.UserID
	timeline.mu.Unlock()
	if timelineUserID != "authenticated-user" {
		t.Fatalf("timeline user_id = %q, want authenticated context tenant", timelineUserID)
	}
	knowledge.mu.Lock()
	knowledgeUserID := knowledge.req.UserID
	knowledge.mu.Unlock()
	if knowledgeUserID != "authenticated-user" {
		t.Fatalf("knowledge user_id = %q, want authenticated context tenant", knowledgeUserID)
	}
}

func TestParallelRetrieveIncludesConfiguredBM25Lane(t *testing.T) {
	timeline := &recordingTimelineStore{}
	knowledge := &recordingKnowledgeStore{}
	vector := &recordingVectorStore{}
	retriever := NewMultiDimensionalRetriever(timeline, knowledge, vector)
	index := bm25.NewIndex()
	index.Add(bm25.Document{
		DocID:       "doc-lexical",
		TenantID:    "user-1",
		WorkspaceID: "workspace-1",
		Title:       "memory security",
		Content:     "agent memory poisoning evidence",
	})
	retriever.SetBM25Index(index)

	results, err := retriever.ParallelRetrieve(context.Background(), &models.MultiDimensionalQuery{
		VectorQueries: []string{"memory poisoning"},
		KeyConcepts:   []string{"memory poisoning"},
		UserID:        "user-1",
		WorkspaceID:   "workspace-1",
	})
	if err != nil {
		t.Fatalf("ParallelRetrieve() error = %v", err)
	}
	if results.BM25Count != 1 || len(results.BM25Results) != 1 {
		t.Fatalf("BM25 results = count:%d rows:%d, want one", results.BM25Count, len(results.BM25Results))
	}
	if results.SourceStatuses["bm25"] != "success" {
		t.Fatalf("BM25 status = %q, want success", results.SourceStatuses["bm25"])
	}
	if results.BM25Results[0].Metadata["retrieval_source"] != "bm25" {
		t.Fatalf("BM25 metadata = %#v, want retrieval_source=bm25", results.BM25Results[0].Metadata)
	}
}

func TestParallelRetrieveUsesAuthenticatedTenantForBM25(t *testing.T) {
	retriever := NewMultiDimensionalRetriever(&recordingTimelineStore{}, &recordingKnowledgeStore{}, &recordingVectorStore{})
	index := bm25.NewIndex()
	index.Add(bm25.Document{DocID: "same", UserID: "user-a", TenantID: "tenant-a", WorkspaceID: "workspace-a", Content: "shared token"})
	index.Add(bm25.Document{DocID: "same", UserID: "user-b", TenantID: "tenant-b", WorkspaceID: "workspace-a", Content: "shared token"})
	retriever.SetBM25Index(index)
	ctx := context.WithValue(context.Background(), "tenant_id", "tenant-b")
	results, err := retriever.ParallelRetrieve(ctx, &models.MultiDimensionalQuery{VectorQueries: []string{"shared token"}, UserID: "user-b", WorkspaceID: "workspace-a"})
	if err != nil {
		t.Fatalf("ParallelRetrieve() error = %v", err)
	}
	if len(results.BM25Results) != 1 || results.BM25Results[0].Content != "shared token" || results.BM25Results[0].UserID != "tenant-b" {
		t.Fatalf("tenant-scoped BM25 results = %#v", results.BM25Results)
	}
}

func mapsEqual(left, right map[string]string) bool {
	if len(left) != len(right) {
		return false
	}
	for key, value := range left {
		if right[key] != value {
			return false
		}
	}
	return true
}
