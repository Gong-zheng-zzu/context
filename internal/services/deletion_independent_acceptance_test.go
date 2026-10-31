package services

import (
	"context"
	"errors"
	"path/filepath"
	"testing"

	"github.com/contextkeeper/service/internal/utils"
)

func TestIndependentAcceptanceDeletionPartialFailureRetriesWithAudit(t *testing.T) {
	const user, session = "synthetic-acceptance-owner", "synthetic-acceptance-session"
	local := newOwnedSessionStore(t, user, session)
	vector := &fakeSessionReplica{count: 3}
	timeline := &fakeSessionReplica{count: 3, deleteErr: errors.New("simulated independent fault")}
	graph := &fakeSessionReplica{count: 3}
	service := NewSessionDeletionService(local,
		sessionReplicaBinding{name: "qdrant", replica: vector},
		sessionReplicaBinding{name: "timescaledb", replica: timeline},
		sessionReplicaBinding{name: "neo4j", replica: graph},
	)
	chain, err := NewAuditChain(filepath.Join(t.TempDir(), "observer-audit.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	service.SetAuditChain(chain)
	ctx := utils.WithTraceID(context.Background(), "synthetic-deletion-retry-trace")
	failed, err := service.Delete(ctx, user, session, false)
	if err == nil || failed.Complete || vector.count != 0 || timeline.count != 3 || graph.count != 3 {
		t.Fatalf("partial failure must remain explicit and bounded: %#v err=%v", failed, err)
	}
	if _, err := local.GetSessionOwner(session); err != nil {
		t.Fatal("local owner state must survive a failed durable cascade")
	}
	if err := chain.Verify(); err != nil {
		t.Fatalf("failure event must remain auditable: %v", err)
	}
	timeline.deleteErr = nil
	retried, err := service.Delete(ctx, user, session, false)
	if err != nil || !retried.Complete || vector.count != 0 || timeline.count != 0 || graph.count != 0 {
		t.Fatalf("retry did not complete remaining stores: %#v err=%v", retried, err)
	}
	if failed.VerificationID != retried.VerificationID || retried.TraceID != failed.TraceID {
		t.Fatal("failure and retry must share scope verification identity and trace")
	}
	second, err := service.Delete(ctx, user, session, false)
	if err != nil || !second.Complete || !second.Idempotent {
		t.Fatalf("second delete without reseeding must be idempotent: %#v err=%v", second, err)
	}
	if err := chain.Verify(); err != nil {
		t.Fatalf("failure/retry/idempotent audit chain invalid: %v", err)
	}
}
