package memoryledger

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func testRecord() Record {
	return Record{Scope: Scope{"tenant", "workspace", "user", "session"}, DocID: "doc", SourceID: "registered-tool", SourceType: "tool_result", Decision: "allow", Content: "approved synthetic project facts", TraceID: "trace"}
}

func TestLedgerRestartEncryptionScopeAndImmutableVersion(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "ledger.db")
	key := bytes.Repeat([]byte{7}, 32)
	l, err := Open(path, key)
	if err != nil {
		t.Fatal(err)
	}
	r := testRecord()
	saved, err := l.Put(ctx, r, false)
	if err != nil {
		t.Fatal(err)
	}
	if l.Visible(ctx, r.Scope, r.DocID, saved.ContentHash) {
		t.Fatal("pending replica write was visible")
	}
	if err = l.FinishWrite(ctx, r.Scope, r.DocID, map[string]string{"vector": "success", "bm25": "success", "graph_2hop": "failed", "timeline": "failed"}); err != nil {
		t.Fatal(err)
	}
	if _, err = l.db.Exec("UPDATE memory_records SET next_retry=0"); err != nil {
		t.Fatal(err)
	}
	if !l.Visible(ctx, r.Scope, r.DocID, saved.ContentHash) {
		t.Fatal("approved partial write must retain explicit replica state")
	}
	other := r.Scope
	other.TenantID = "other"
	if l.Visible(ctx, other, r.DocID, saved.ContentHash) {
		t.Fatal("cross tenant visible")
	}
	r.Content = "different version"
	if _, err = l.Put(ctx, r, false); !errors.Is(err, ErrConflict) {
		t.Fatalf("immutable version: %v", err)
	}
	if err = l.Close(); err != nil {
		t.Fatal(err)
	}
	l, err = Open(path, key)
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	rows, err := l.Approved(ctx)
	if err != nil || len(rows) != 1 || rows[0].Content != testRecord().Content {
		t.Fatalf("restart: %v %#v", err, rows)
	}
	retry, err := l.Pending(ctx, 20)
	if err != nil || len(retry) != 1 {
		t.Fatalf("durable outbox: %v %d", err, len(retry))
	}
	if err = l.FinishWrite(ctx, r.Scope, r.DocID, map[string]string{"vector": "success", "bm25": "success", "graph_2hop": "success", "timeline": "success"}); err != nil {
		t.Fatal(err)
	}
	retry, err = l.Pending(ctx, 20)
	if err != nil || len(retry) != 0 {
		t.Fatalf("completed outbox: %v", err)
	}
	for _, name := range []string{path, path + "-wal"} {
		data, _ := os.ReadFile(name)
		if bytes.Contains(data, []byte(testRecord().Content)) {
			t.Fatal("plaintext in SQLite/WAL")
		}
	}
}

func TestQuarantineReviewAndTerminalDeletion(t *testing.T) {
	ctx := context.Background()
	l, err := Open(filepath.Join(t.TempDir(), "ledger.db"), bytes.Repeat([]byte{8}, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	r := testRecord()
	r.Decision = "quarantine"
	saved, err := l.Put(ctx, r, true)
	if err != nil {
		t.Fatal(err)
	}
	if l.Visible(ctx, r.Scope, r.DocID, saved.ContentHash) {
		t.Fatal("quarantine visible")
	}
	other := r.Scope
	other.WorkspaceID = "foreign"
	if _, err = l.Review(ctx, other, r.DocID, true, "admin"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("foreign review: %v", err)
	}
	approved, err := l.Review(ctx, r.Scope, r.DocID, true, "admin")
	if err != nil || approved.State != "pending" {
		t.Fatalf("approval: %v %#v", err, approved)
	}
	if _, err = l.Review(ctx, r.Scope, r.DocID, true, "admin"); !errors.Is(err, ErrConflict) {
		t.Fatalf("duplicate review: %v", err)
	}
	if err = l.BeginDelete(ctx, r.Scope.UserID, r.Scope.SessionID); err != nil {
		t.Fatal(err)
	}
	if err = l.FinishWrite(ctx, r.Scope, r.DocID, map[string]string{"vector": "success"}); !errors.Is(err, ErrConflict) {
		t.Fatalf("late retry resurrected: %v", err)
	}
	if _, err = l.Put(ctx, r, false); !errors.Is(err, ErrDeleting) {
		t.Fatalf("reuse deleted session: %v", err)
	}
	if err = l.FinishDelete(ctx, r.Scope.UserID, r.Scope.SessionID); err != nil {
		t.Fatal(err)
	}
	if err = l.BeginDelete(ctx, r.Scope.UserID, r.Scope.SessionID); err != nil {
		t.Fatal(err)
	}
	if err = l.FinishDelete(ctx, r.Scope.UserID, r.Scope.SessionID); err != nil {
		t.Fatal(err)
	}
	rows, _ := l.Approved(ctx)
	if len(rows) != 0 {
		t.Fatal("deleted content rebuilt")
	}
	rows, _ = l.Pending(ctx, 20)
	if len(rows) != 0 {
		t.Fatal("deleted jobs retried")
	}
}

func TestExpiredQuarantineCannotBeApproved(t *testing.T) {
	ctx := context.Background()
	l, err := Open(filepath.Join(t.TempDir(), "l.db"), bytes.Repeat([]byte{9}, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	r := testRecord()
	r.ExpiresAt = time.Now().Add(-time.Second)
	if _, err = l.Put(ctx, r, true); err != nil {
		t.Fatal(err)
	}
	if _, err = l.Review(ctx, r.Scope, r.DocID, true, "admin"); !errors.Is(err, ErrConflict) {
		t.Fatalf("expired approval: %v", err)
	}
	if err = l.Expire(ctx); err != nil {
		t.Fatal(err)
	}
	row, err := l.Get(ctx, r.Scope, r.DocID)
	if err != nil || row.Content != "" || row.State != "rejected" {
		t.Fatalf("expiry: %v %#v", err, row)
	}
}

func TestDeletionPreservesControlAndQueuesOnlyFailedTarget(t *testing.T) {
	ctx := context.Background()
	l, err := Open(filepath.Join(t.TempDir(), "ledger.db"), bytes.Repeat([]byte{3}, 32))
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	r := testRecord()
	if _, err = l.Put(ctx, r, false); err != nil {
		t.Fatal(err)
	}
	control := r
	control.SessionID = "control"
	saved, err := l.Put(ctx, control, false)
	if err != nil {
		t.Fatal(err)
	}
	if err = l.FinishWrite(ctx, control.Scope, control.DocID, map[string]string{"bm25": "success"}); err != nil {
		t.Fatal(err)
	}
	if err = l.BeginDelete(ctx, r.UserID, r.SessionID); err != nil {
		t.Fatal(err)
	}
	pending, err := l.PendingDeletions(ctx)
	if err != nil || len(pending) != 1 || pending[0].SessionID != r.SessionID {
		t.Fatalf("deletion outbox: %v %#v", err, pending)
	}
	if !l.Visible(ctx, control.Scope, control.DocID, saved.ContentHash) {
		t.Fatal("control data lost")
	}
	if err = l.FinishDelete(ctx, r.UserID, r.SessionID); err != nil {
		t.Fatal(err)
	}
	pending, err = l.PendingDeletions(ctx)
	if err != nil || len(pending) != 0 {
		t.Fatal("successful delete still retried")
	}
}
