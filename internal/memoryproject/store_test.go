package memoryproject

import (
	"context"
	"errors"
	"path/filepath"
	"testing"
)

func TestStoreMemberBootstrapRemovalAndReopen(t *testing.T) {
	dir := t.TempDir()
	s, err := OpenDirectory(dir)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	m, err := s.EnsureBootstrapMember(ctx, "t1", "w1", "xiaolin", RoleMember)
	if err != nil || m.Status != StatusActive {
		t.Fatalf("bootstrap: %#v %v", m, err)
	}
	// Unknown member cannot self-enroll once the workspace is initialized.
	if _, err = s.EnsureBootstrapMember(ctx, "t1", "w1", "xiaozhou", RoleMember); !errors.Is(err, ErrForbidden) {
		t.Fatalf("unexpected auto enrollment: %v", err)
	}
	if _, err = s.AddMember(ctx, "t1", "w1", "xiaolin", "xiaozhou", RoleMember); err != nil {
		t.Fatal(err)
	}
	if _, err = s.RemoveMember(ctx, "t1", "w1", "xiaolin", "xiaozhou", "left project"); err != nil {
		t.Fatal(err)
	}
	// Removed member must not be resurrected by bootstrap or implicit ensure.
	if _, err = s.EnsureBootstrapMember(ctx, "t1", "w1", "xiaozhou", RoleMember); !errors.Is(err, ErrForbidden) {
		t.Fatalf("removed member reactivated: %v", err)
	}
	if err = s.Close(); err != nil {
		t.Fatal(err)
	}
	s2, err := Open(filepath.Join(dir, "project-memory.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer s2.Close()
	if _, err = s2.EnsureBootstrapMember(ctx, "t1", "w1", "xiaozhou", RoleMember); !errors.Is(err, ErrForbidden) {
		t.Fatalf("removed state lost after reopen: %v", err)
	}
}

func TestStoreVersionReviewWithdrawAndPersistence(t *testing.T) {
	dir := t.TempDir()
	s, err := OpenDirectory(dir)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	d, err := s.CreateProposal(ctx, Proposal{TenantID: "t1", WorkspaceID: "w1", AuthorID: "xiaolin", SourceDocID: "doc-42", SourceSessionID: "sess-a", SourceContentHash: "abc", SourceVersion: 1}, "DEV-42 fix", "Use /api/v1/auth/token instead of legacy path.", false)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = s.SearchPublished(ctx, "t1", "w1", "DEV-42", 10); err != nil {
		t.Fatal(err)
	}
	items, _ := s.SearchPublished(ctx, "t1", "w1", "DEV-42", 10)
	if len(items) != 0 {
		t.Fatal("pending proposal visible before approval")
	}
	if _, _, err = s.ReviewVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "reviewer", "approve", "ok", 2); !errors.Is(err, ErrConflict) {
		t.Fatalf("stale version accepted: %v", err)
	}
	pub, dup, err := s.ReviewVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "reviewer", "approve", "ok", 1)
	if err != nil || dup || pub.Version.State != StatePublished {
		t.Fatalf("approve: %#v %v %v", pub, dup, err)
	}
	pub2, dup, err := s.ReviewVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "reviewer", "approve", "ok again", 1)
	if err != nil || !dup || !pub2.Version.PublishedAt.Equal(pub.Version.PublishedAt) {
		t.Fatalf("repeat approve not idempotent: %#v %v %v", pub2, dup, err)
	}
	// Content change requires a new version and hides superseded content.
	d2, err := s.AddVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "xiaolin", "DEV-42 fix v2", "Updated token endpoint notes.", false, 1)
	if err != nil || d2.Version.Version != 2 || d2.Version.State != StatePendingReview {
		t.Fatalf("add version: %#v %v", d2, err)
	}
	items, _ = s.SearchPublished(ctx, "t1", "w1", "DEV-42", 10)
	if len(items) != 0 {
		t.Fatal("superseded or pending version leaked")
	}
	if _, _, err = s.ReviewVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "reviewer", "approve", "old", 1); !errors.Is(err, ErrConflict) {
		t.Fatalf("old approval applied to new version: %v", err)
	}
	if _, _, err = s.ReviewVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "reviewer", "approve", "ok", 2); err != nil {
		t.Fatal(err)
	}
	if err = s.Close(); err != nil {
		t.Fatal(err)
	}

	s2, err := Open(filepath.Join(dir, "project-memory.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer s2.Close()
	items, err = s2.SearchPublished(ctx, "t1", "w1", "token", 10)
	if err != nil || len(items) != 1 || items[0].Version.Version != 2 {
		t.Fatalf("reopen persistence: len=%d err=%v", len(items), err)
	}
	if _, _, err = s2.WithdrawProposal(ctx, "t1", "w1", d.Proposal.ProposalID, "reviewer", "revoked"); err != nil {
		t.Fatal(err)
	}
	items, _ = s2.SearchPublished(ctx, "t1", "w1", "token", 10)
	if len(items) != 0 {
		t.Fatal("withdrawn item still searchable")
	}
	if _, _, err = s2.ReviewVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "reviewer", "approve", "again", 2); !errors.Is(err, ErrConflict) {
		t.Fatalf("withdrawn proposal re-approved: %v", err)
	}
}

func TestStoreWithdrawBySession(t *testing.T) {
	s, err := OpenDirectory(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	ctx := context.Background()
	d, err := s.CreateProposal(ctx, Proposal{TenantID: "t1", WorkspaceID: "w1", AuthorID: "xiaolin", SourceDocID: "doc-1", SourceSessionID: "sess-1", SourceContentHash: "h", SourceVersion: 1}, "Login 404", "Fix login 404 by updating route.", false)
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err = s.ReviewVersion(ctx, "t1", "w1", d.Proposal.ProposalID, "rev", "approve", "", 1); err != nil {
		t.Fatal(err)
	}
	n, err := s.WithdrawBySession(ctx, "xiaolin", "sess-1", "system", "source deleted")
	if err != nil || n != 1 {
		t.Fatalf("withdraw by session: %d %v", n, err)
	}
	items, err := s.SearchPublished(ctx, "t1", "w1", "login", 10)
	if err != nil || len(items) != 0 {
		t.Fatalf("source deletion left searchable summary: %d %v", len(items), err)
	}
}
