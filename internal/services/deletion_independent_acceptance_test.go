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
	if err == nil || failed.Complete {
		t.Fatalf("partial failure must remain explicit: %#v err=%v", failed, err)
	}
	// 语义已变更：一处失败不再中断，其余存储仍要尝试。
	// 因此 graph 也会被清空，唯一"没被删掉"的是失败的那个副本。
	var partial *PartialDeletionError
	if !errors.As(err, &partial) {
		t.Fatalf("expected PartialDeletionError, got %T err=%v", err, err)
	}
	if vector.count != 0 || timeline.count != 3 || graph.count != 0 {
		t.Fatalf("all stores must be attempted: vector=%d timeline=%d graph=%d",
			vector.count, timeline.count, graph.count)
	}
	if len(partial.Failed) != 1 || partial.Failed[0] != "timescaledb" {
		t.Fatalf("failed store list wrong: %v", partial.Failed)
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
