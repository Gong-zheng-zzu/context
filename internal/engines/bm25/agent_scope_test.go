package bm25

import (
	"context"
	"testing"
)

func TestAgentBM25FiltersUserAndSessionBeforeLimit(t *testing.T) {
	idx := NewIndex()
	for _, doc := range []Document{
		{DocID: "foreign", TenantID: "t", WorkspaceID: "w", UserID: "other", SessionID: "s", Content: "alpha alpha alpha"},
		{DocID: "session-other", TenantID: "t", WorkspaceID: "w", UserID: "u", SessionID: "other", Content: "alpha alpha"},
		{DocID: "owned", TenantID: "t", WorkspaceID: "w", UserID: "u", SessionID: "s", Content: "alpha"},
	} {
		idx.Upsert(doc)
	}
	rows := idx.Search(context.Background(), SearchRequest{Query: "alpha", TenantID: "t", WorkspaceID: "w", UserID: "u", SessionID: "s", Limit: 1})
	if len(rows) != 1 || rows[0].DocID != "owned" {
		t.Fatalf("scope leak %#v", rows)
	}
}

func TestAgentBM25ScoringDoesNotDependOnOtherTenantCorpus(t *testing.T) {
	idx:=NewIndex();idx.Upsert(Document{DocID:"own",TenantID:"t",WorkspaceID:"w",UserID:"u",SessionID:"s",Content:"alpha queue"})
	request:=SearchRequest{Query:"alpha",TenantID:"t",WorkspaceID:"w",UserID:"u",SessionID:"s",Limit:5}
	before:=idx.Search(context.Background(),request)[0].Score
	idx.Upsert(Document{DocID:"foreign",TenantID:"foreign",WorkspaceID:"w",UserID:"u",SessionID:"s",Content:"alpha alpha alpha long document"})
	after:=idx.Search(context.Background(),request)[0].Score
	if before!=after { t.Fatalf("foreign corpus changes owner score: %v != %v",before,after) }
}
