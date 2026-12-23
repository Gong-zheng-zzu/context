package services

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"testing"

	"github.com/contextkeeper/service/internal/engines/bm25"
	"github.com/contextkeeper/service/internal/models"
	"github.com/contextkeeper/service/internal/store"
	"github.com/contextkeeper/service/internal/utils"
)

type fakeSessionReplica struct {
	count     int64
	deleteErr error
	leaveOne  bool
}

type fakeSessionVectorStore struct {
	records   []*models.VectorRecord
	deleted   []string
	deleteErr error
}

func (f *fakeSessionVectorStore) GetVectorsByUserID(_ context.Context, _ string, _ string) ([]*models.VectorRecord, error) {
	return f.records, nil
}

func (f *fakeSessionVectorStore) DeleteVectors(_ context.Context, _ string, ids []string) error {
	if f.deleteErr != nil {
		return f.deleteErr
	}
	f.deleted = append(f.deleted, ids...)
	remaining := make([]*models.VectorRecord, 0, len(f.records))
	for _, record := range f.records {
		deleteRecord := false
		for _, id := range ids {
			if record.ID == id {
				deleteRecord = true
				break
			}
		}
		if !deleteRecord {
			remaining = append(remaining, record)
		}
	}
	f.records = remaining
	return nil
}

func (f *fakeSessionReplica) CountSessionReplicaRecords(context.Context, string, string) (int64, error) {
	return f.count, nil
}

func (f *fakeSessionReplica) DeleteSessionReplicaRecords(context.Context, string, string) (int64, error) {
	if f.deleteErr != nil {
		return 0, f.deleteErr
	}
	deleted := f.count
	if f.leaveOne && f.count > 0 {
		f.count = 1
	} else {
		f.count = 0
	}
	return deleted - f.count, nil
}

func newOwnedSessionStore(t *testing.T, userID, sessionID string) *store.SessionStore {
	t.Helper()
	sessionStore, err := store.NewSessionStore(t.TempDir())
	if err != nil {
		t.Fatalf("create session store: %v", err)
	}
	if err := sessionStore.SetSessionMetadata(sessionID, "userId", userID); err != nil {
		t.Fatalf("set session owner: %v", err)
	}
	return sessionStore
}

func TestSessionDeletionDeletesAllReplicasBeforeLocalArtifacts(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-a")
	timelineReplica := &fakeSessionReplica{count: 3}
	graphReplica := &fakeSessionReplica{count: 2}
	service := NewSessionDeletionService(sessionStore,
		sessionReplicaBinding{name: "timescaledb", replica: timelineReplica},
		sessionReplicaBinding{name: "neo4j", replica: graphReplica},
	)
	auditPath := filepath.Join(t.TempDir(), "audit", "session-deletions.jsonl")
	chain, err := NewAuditChain(auditPath)
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	service.SetAuditChain(chain)

	ctx := utils.WithTraceID(context.Background(), "deletion-trace-001")
	result, err := service.Delete(ctx, "owner", "session-a", false)
	if err != nil {
		t.Fatalf("delete cascade: %v", err)
	}
	if !result.Complete {
		t.Fatal("successful verified cascade must be marked complete")
	}
	if result.TraceID != "deletion-trace-001" || result.VerificationID == "" || result.ScopeSHA256 == "" || result.EvidenceSHA256 == "" || result.VerifiedAt.IsZero() {
		t.Fatalf("missing deletion evidence: %#v", result)
	}
	if !regexp.MustCompile(`^[a-f0-9]{64}$`).MatchString(result.ScopeSHA256) || !regexp.MustCompile(`^[a-f0-9]{64}$`).MatchString(result.EvidenceSHA256) {
		t.Fatalf("invalid deletion hashes: scope=%q evidence=%q", result.ScopeSHA256, result.EvidenceSHA256)
	}
	if len(result.Stores) != 3 {
		t.Fatalf("stores = %d, want 3", len(result.Stores))
	}
	for _, storeResult := range result.Stores {
		if storeResult.After != 0 || storeResult.Status != "deleted" {
			t.Fatalf("unexpected store result: %#v", storeResult)
		}
	}
	if _, err := sessionStore.GetSessionOwner("session-a"); !errors.Is(err, store.ErrSessionNotFound) {
		t.Fatalf("local session should be removed, err=%v", err)
	}
	if err := chain.Verify(); err != nil {
		t.Fatalf("audit chain verification failed: %v", err)
	}
	if _, err := os.Stat(auditPath); err != nil {
		t.Fatalf("audit chain was not persisted: %v", err)
	}
}

func TestSessionDeletionVerifiesBM25ReplicaAndIncludesItInEvidence(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-bm25")
	index := bm25.NewIndex()
	index.Add(bm25.Document{DocID: "doc-a", UserID: "owner", TenantID: "tenant-owner", WorkspaceID: "workspace-owner", SessionID: "session-bm25", Content: "agent memory"})
	index.Add(bm25.Document{DocID: "doc-control", UserID: "control", TenantID: "tenant-control", WorkspaceID: "workspace-control", SessionID: "session-control", Content: "agent memory"})
	service := NewSessionDeletionService(sessionStore)
	service.AddBM25IndexReplica(index)

	preview, err := service.Delete(context.Background(), "owner", "session-bm25", true)
	if err != nil || preview.Complete {
		t.Fatalf("dry-run result=%#v err=%v", preview, err)
	}
	if preview.Stores[0].Before != 1 || preview.Stores[0].After != 1 || index.CountSessionByUser("owner", "session-bm25") != 1 {
		t.Fatalf("dry-run changed BM25 index: result=%#v", preview)
	}

	result, err := service.Delete(context.Background(), "owner", "session-bm25", false)
	if err != nil || !result.Complete {
		t.Fatalf("delete result=%#v err=%v", result, err)
	}
	if len(result.Stores) != 2 || result.Stores[0].Store != "bm25_index" || result.Stores[0].Before != 1 || result.Stores[0].Deleted != 1 || result.Stores[0].After != 0 {
		t.Fatalf("BM25 replica missing from deletion evidence: %#v", result.Stores)
	}
	if index.CountSessionByUser("owner", "session-bm25") != 0 || index.CountSessionByUser("control", "session-control") != 1 {
		t.Fatal("BM25 deletion did not remove exactly the target session")
	}
	if result.EvidenceSHA256 == "" {
		t.Fatal("deletion evidence hash missing")
	}
}

func TestSessionDeletionReplicaFailureLeavesLocalSessionRetryable(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-b")
	service := NewSessionDeletionService(sessionStore,
		sessionReplicaBinding{name: "timescaledb", replica: &fakeSessionReplica{count: 1, deleteErr: errors.New("db unavailable")}},
	)

	result, err := service.Delete(context.Background(), "owner", "session-b", false)
	if err == nil {
		t.Fatal("replica failure must fail the cascade")
	}
	if result.Complete {
		t.Fatal("failed cascade must never be marked complete")
	}
	if _, err := sessionStore.GetSessionOwner("session-b"); err != nil {
		t.Fatalf("local session must remain for retry, err=%v", err)
	}
}

func TestSessionDeletionResidualReplicaFailsVerification(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-c")
	service := NewSessionDeletionService(sessionStore,
		sessionReplicaBinding{name: "neo4j", replica: &fakeSessionReplica{count: 2, leaveOne: true}},
	)

	result, err := service.Delete(context.Background(), "owner", "session-c", false)
	if err == nil {
		t.Fatal("residual data must fail verification")
	}
	if result.Complete || result.Stores[0].After != 1 {
		t.Fatalf("unexpected failed result: %#v", result)
	}
	if _, err := sessionStore.GetSessionOwner("session-c"); err != nil {
		t.Fatalf("local session must remain for retry, err=%v", err)
	}
}

func TestSessionDeletionRejectsNonOwner(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-d")
	service := NewSessionDeletionService(sessionStore)

	result, err := service.Delete(context.Background(), "other-user", "session-d", false)
	if !errors.Is(err, ErrSessionOwnerMismatch) {
		t.Fatalf("err = %v, want owner mismatch", err)
	}
	if result.Complete {
		t.Fatal("owner mismatch must not be marked complete")
	}
	if _, err := sessionStore.GetSessionOwner("session-d"); err != nil {
		t.Fatalf("other user must not delete the session, err=%v", err)
	}
}

func TestSessionDeletionDryRunPreservesAllStores(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-dry-run")
	replica := &fakeSessionReplica{count: 4}
	service := NewSessionDeletionService(sessionStore,
		sessionReplicaBinding{name: "timescaledb", replica: replica},
	)

	result, err := service.Delete(context.Background(), "owner", "session-dry-run", true)
	if err != nil {
		t.Fatalf("dry-run: %v", err)
	}
	if result.Complete || replica.count != 4 {
		t.Fatalf("dry-run modified completion or replica state: %#v", result)
	}
	for _, storeResult := range result.Stores {
		if storeResult.Status != "dry_run" || storeResult.Before != storeResult.After || storeResult.Deleted != 0 {
			t.Fatalf("unexpected dry-run result: %#v", storeResult)
		}
	}
	if _, err := sessionStore.GetSessionOwner("session-dry-run"); err != nil {
		t.Fatalf("dry-run removed local session: %v", err)
	}
}

func TestSessionDeletionFailsClosedWhenReplicaIsUnavailable(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-unavailable")
	service := NewSessionDeletionService(sessionStore,
		sessionReplicaBinding{name: "neo4j", skipReason: "not enabled"},
	)
	result, err := service.Delete(context.Background(), "owner", "session-unavailable", false)
	if err == nil || result.Complete {
		t.Fatalf("unavailable replica must fail closed: result=%#v err=%v", result, err)
	}
	if len(result.Stores) != 1 || result.Stores[0].Status != "unavailable" {
		t.Fatalf("unexpected unavailable store evidence: %#v", result.Stores)
	}
	if _, ownerErr := sessionStore.GetSessionOwner("session-unavailable"); ownerErr != nil {
		t.Fatalf("failed deletion must preserve local session: %v", ownerErr)
	}
}

func TestSessionDeletionVerificationIDIsStableAcrossRetries(t *testing.T) {
	firstStore := newOwnedSessionStore(t, "owner", "session-stable")
	first, err := NewSessionDeletionService(firstStore, sessionReplicaBinding{name: "timescaledb", replica: &fakeSessionReplica{count: 1}}).Delete(context.Background(), "owner", "session-stable", true)
	if err != nil {
		t.Fatalf("first dry run: %v", err)
	}
	secondStore := newOwnedSessionStore(t, "owner", "session-stable")
	second, err := NewSessionDeletionService(secondStore, sessionReplicaBinding{name: "timescaledb", replica: &fakeSessionReplica{count: 1}}).Delete(context.Background(), "owner", "session-stable", true)
	if err != nil {
		t.Fatalf("second dry run: %v", err)
	}
	if first.VerificationID != second.VerificationID || first.EvidenceSHA256 != second.EvidenceSHA256 {
		t.Fatalf("stable proof identity changed: first=%#v second=%#v", first, second)
	}
}

func TestSessionDeletionFailsClosedWhenAuditChainCannotAppend(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-audit-failure")
	service := NewSessionDeletionService(sessionStore)
	auditDirectory := t.TempDir()
	chain, err := NewAuditChain(auditDirectory)
	if err != nil {
		t.Fatalf("create audit chain: %v", err)
	}
	service.SetAuditChain(chain)
	result, err := service.Delete(context.Background(), "owner", "session-audit-failure", false)
	if err == nil || result.Complete || result.AuditError == "" {
		t.Fatalf("audit failure must fail closed: result=%#v err=%v", result, err)
	}
	if _, ownerErr := sessionStore.GetSessionOwner("session-audit-failure"); ownerErr != nil {
		t.Fatalf("audit failure must preserve local session: %v", ownerErr)
	}
}

func TestSessionDeletionVectorReplicaUsesConfiguredCollectionAndSessionScope(t *testing.T) {
	sessionStore := newOwnedSessionStore(t, "owner", "session-e")
	vectorStore := &fakeSessionVectorStore{records: []*models.VectorRecord{
		{ID: "target", Metadata: map[string]interface{}{"user_id": "owner", "session_id": "session-e"}},
		{ID: "other-session", Metadata: map[string]interface{}{"user_id": "owner", "session_id": "session-other"}},
		{ID: "other-user", Metadata: map[string]interface{}{"user_id": "other-user", "session_id": "session-e"}},
	}}
	service, err := NewSessionDeletionServiceWithVectorStore(sessionStore, vectorStore, "nursing_records")
	if err != nil {
		t.Fatalf("create complete deletion service: %v", err)
	}

	result, err := service.Delete(context.Background(), "owner", "session-e", false)
	if err != nil {
		t.Fatalf("delete cascade: %v", err)
	}
	if !result.Complete || len(vectorStore.deleted) != 1 || vectorStore.deleted[0] != "target" {
		t.Fatalf("unexpected Qdrant deletion result: %#v, deleted=%v", result, vectorStore.deleted)
	}
	if len(vectorStore.records) != 2 || vectorStore.records[0].ID != "other-session" || vectorStore.records[1].ID != "other-user" {
		t.Fatalf("another session's vector was affected: %#v", vectorStore.records)
	}
}

// A session's durable replicas can outlive its local artifacts: the session file
// lives inside the application container while the vector, timeline and graph
// stores live in their own stores. Recreating the container therefore leaves the
// local lane absent next to replicas that still hold the session's records.
//
// The cascade must clean those replicas instead of answering "not found". Callers
// read not-found as "already clean" and then skip the cleanup entirely, which
// lets a newly seeded corpus silently share the session with the previous one and
// invalidates every retrieval metric measured afterwards.
func TestSessionDeletionCleansOrphanedReplicasWhenLocalArtifactsAreAbsent(t *testing.T) {
	sessionStore, err := store.NewSessionStore(t.TempDir())
	if err != nil {
		t.Fatalf("create session store: %v", err)
	}
	// Deliberately no SetSessionMetadata: the local session file is gone.
	timelineReplica := &fakeSessionReplica{count: 3}
	graphReplica := &fakeSessionReplica{count: 2}
	service := NewSessionDeletionService(sessionStore,
		sessionReplicaBinding{name: "timescaledb", replica: timelineReplica},
		sessionReplicaBinding{name: "neo4j", replica: graphReplica},
	)

	result, err := service.Delete(context.Background(), "owner", "session-orphaned", false)
	if err != nil {
		t.Fatalf("an absent local session must not fail the cascade: %v", err)
	}
	if !result.Complete {
		t.Fatal("a verified replica cleanup must be marked complete")
	}
	if timelineReplica.count != 0 || graphReplica.count != 0 {
		t.Fatalf("replica records survived: timeline=%d graph=%d", timelineReplica.count, graphReplica.count)
	}
	for _, storeResult := range result.Stores {
		if storeResult.Status != "deleted" || storeResult.After != 0 {
			t.Fatalf("unexpected store result: %#v", storeResult)
		}
		if storeResult.Store == "session_file_cache" && storeResult.Before != 0 {
			t.Fatalf("an absent local lane must report before=0, got %d", storeResult.Before)
		}
	}
}

// The preflight must reach the same verdict. A false "already clean" dry-run is
// precisely what let stale records survive in production, because the cleanup
// tooling treats a not-found preflight as proof that nothing needs deleting.
func TestSessionDeletionDryRunReportsOrphanedReplicasInsteadOfNotBeingFound(t *testing.T) {
	sessionStore, err := store.NewSessionStore(t.TempDir())
	if err != nil {
		t.Fatalf("create session store: %v", err)
	}
	replica := &fakeSessionReplica{count: 5}
	service := NewSessionDeletionService(sessionStore,
		sessionReplicaBinding{name: "qdrant", replica: replica},
	)

	result, err := service.Delete(context.Background(), "owner", "session-orphaned-dry", true)
	if err != nil {
		t.Fatalf("dry-run over orphaned replicas must not fail: %v", err)
	}
	if result.Complete {
		t.Fatal("dry-run must never report completion")
	}
	if replica.count != 5 {
		t.Fatalf("dry-run modified the replica: %d", replica.count)
	}

	var local SessionDeletionStoreResult
	foundLocal := false
	for _, storeResult := range result.Stores {
		if storeResult.Store == "session_file_cache" {
			local = storeResult
			foundLocal = true
		}
	}
	if !foundLocal {
		t.Fatal("dry-run did not report the local lane")
	}
	if local.Status != "dry_run" || local.Before != 0 || local.After != 0 || local.Deleted != 0 {
		t.Fatalf("unexpected local lane in dry-run: %#v", local)
	}
}

func TestProductionSessionDeletionOmitsDisabledReplicas(t *testing.T) {
	t.Setenv("TIMELINE_STORAGE_ENABLED", "false")
	t.Setenv("KNOWLEDGE_GRAPH_ENABLED", "false")
	t.Setenv("MULTI_DIM_VECTOR_ENABLED", "true")
	t.Setenv("VECTOR_STORE_TYPE", "local")
	t.Setenv("DELETION_EVIDENCE_DIR", t.TempDir())
	sessionStore := newOwnedSessionStore(t, "owner", "session-local-only")
	service, closeReplicas, err := NewProductionSessionDeletionService(sessionStore)
	if err != nil {
		t.Fatalf("constructor must succeed when optional stores are disabled: %v", err)
	}
	defer closeReplicas()
	if len(service.replicas) != 0 {
		t.Fatalf("disabled optional stores must not be required replicas, got %d bindings", len(service.replicas))
	}
	result, err := service.Delete(context.Background(), "owner", "session-local-only", false)
	if err != nil || !result.Complete {
		t.Fatalf("local-only deployment delete must complete: result=%#v err=%v", result, err)
	}
}
