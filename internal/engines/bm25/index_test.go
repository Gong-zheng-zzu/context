package bm25

import (
	"context"
	"testing"
)

func TestIndexRanksPhraseAndEnforcesScope(t *testing.T) {
	idx := NewIndex()
	idx.Add(Document{DocID: "a", TenantID: "tenant-a", WorkspaceID: "w1", Title: "memory poisoning", Content: "indirect prompt injection waits for a trigger"})
	idx.Add(Document{DocID: "b", TenantID: "tenant-a", WorkspaceID: "w1", Title: "unrelated", Content: "prompt injection"})
	idx.Add(Document{DocID: "secret", TenantID: "tenant-b", WorkspaceID: "w1", Title: "memory poisoning", Content: "secret"})
	got := idx.Search(context.Background(), SearchRequest{Query: "memory poisoning", TenantID: "tenant-a", WorkspaceID: "w1", Limit: 10})
	if len(got) != 1 || got[0].DocID != "a" {
		t.Fatalf("scoped results = %#v, want only a", got)
	}
	if got[0].Rank != 1 || got[0].Score <= 0 {
		t.Fatalf("rank/score = %d/%v", got[0].Rank, got[0].Score)
	}
}

func TestIndexUpsertAndRemove(t *testing.T) {
	idx := NewIndex()
	idx.Add(Document{DocID: "a", TenantID: "t", WorkspaceID: "w", SessionID: "s", Content: "old token"})
	idx.Upsert(Document{DocID: "a", TenantID: "t", WorkspaceID: "w", SessionID: "s", Content: "new token"})
	if got := idx.Search(context.Background(), SearchRequest{Query: "old", TenantID: "t", Limit: 10}); len(got) != 0 {
		t.Fatalf("old posting survived upsert: %#v", got)
	}
	idx.RemoveScoped("t", "w", "s", "a")
	if got := idx.Search(context.Background(), SearchRequest{Query: "new", TenantID: "t", Limit: 10}); len(got) != 0 {
		t.Fatalf("removed posting survived: %#v", got)
	}
}

func TestIndexSameDocIDIsolatedAcrossTenantsAndWorkspaces(t *testing.T) {
	idx := NewIndex()
	idx.Add(Document{DocID: "shared", TenantID: "tenant-a", WorkspaceID: "workspace-a", SessionID: "session-a", Content: "alpha secret"})
	idx.Add(Document{DocID: "shared", TenantID: "tenant-b", WorkspaceID: "workspace-b", SessionID: "session-b", Content: "beta secret"})

	for _, tc := range []struct{ tenant, workspace, want string }{
		{"tenant-a", "workspace-a", "alpha secret"},
		{"tenant-b", "workspace-b", "beta secret"},
	} {
		got := idx.Search(context.Background(), SearchRequest{Query: "secret", TenantID: tc.tenant, WorkspaceID: tc.workspace, Limit: 10})
		if len(got) != 1 || got[0].DocID != "shared" || got[0].Content != tc.want {
			t.Fatalf("scope %s/%s results = %#v", tc.tenant, tc.workspace, got)
		}
	}
	idx.RemoveScoped("tenant-a", "workspace-a", "session-a", "shared")
	got := idx.Search(context.Background(), SearchRequest{Query: "secret", TenantID: "tenant-b", WorkspaceID: "workspace-b", Limit: 10})
	if len(got) != 1 || got[0].Content != "beta secret" {
		t.Fatalf("removing tenant A changed tenant B result: %#v", got)
	}
}
