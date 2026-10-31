package services

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/timeline"
)

type acceptanceTimelineStore struct {
	existing *timeline.TimelineEvent
	saved    *timeline.TimelineEvent
	err      error
}

func (s *acceptanceTimelineStore) GetByID(context.Context, string) (*timeline.TimelineEvent, error) {
	return s.existing, s.err
}
func (s *acceptanceTimelineStore) StoreEvent(_ context.Context, event *timeline.TimelineEvent) (string, error) {
	s.saved = event
	return event.ID, s.err
}

func TestAgentMemoryTimelineAuthenticatedProvenance(t *testing.T) {
	scope := knowledge.AgentMemoryScope{TenantID: "tenant", WorkspaceID: "workspace", UserID: "owner", SessionID: "session"}
	store := &acceptanceTimelineStore{}
	when := time.Unix(1500, 0).UTC()
	if err := upsertAgentMemoryTimeline(context.Background(), store, scope, "doc", "already redacted memory", when); err != nil {
		t.Fatal(err)
	}
	event := store.saved
	if event.SourceDocID != "doc" || event.UserID != scope.UserID || event.SessionID != scope.SessionID || event.WorkspaceID != scope.WorkspaceID {
		t.Fatalf("lost authenticated provenance: %#v", event)
	}
	if len(event.Entities) != 1 || event.Entities[0].Type != "authenticated_tenant_scope" || event.Entities[0].Text != scope.TenantID {
		t.Fatal("tenant provenance must be stored explicitly")
	}
	if event.Content != "already redacted memory" || !event.Timestamp.Equal(when) {
		t.Fatal("timeline must preserve sanitized source and event time")
	}
	store.existing = event
	if err := upsertAgentMemoryTimeline(context.Background(), store, scope, "doc", "updated redacted memory", when.Add(time.Hour)); err != nil {
		t.Fatal(err)
	}
	if store.saved.ID != event.ID || !store.saved.Timestamp.Equal(event.Timestamp) {
		t.Fatal("retry must preserve primary key (id, timestamp), not append another event")
	}
}

func TestAgentMemoryTimelineRejectsInvalidScopeAndOwnerCollision(t *testing.T) {
	scope := knowledge.AgentMemoryScope{TenantID: "tenant", WorkspaceID: "workspace", UserID: "owner", SessionID: "session"}
	store := &acceptanceTimelineStore{}
	if err := upsertAgentMemoryTimeline(context.Background(), store, knowledge.AgentMemoryScope{}, "doc", "safe", time.Now()); err == nil {
		t.Fatal("empty server scope accepted")
	}
	if err := upsertAgentMemoryTimeline(context.Background(), store, scope, "", "safe", time.Now()); err == nil {
		t.Fatal("empty doc id accepted")
	}
	store.existing = &timeline.TimelineEvent{UserID: "other", SessionID: scope.SessionID, WorkspaceID: scope.WorkspaceID}
	if err := upsertAgentMemoryTimeline(context.Background(), store, scope, "doc", "safe", time.Now()); err == nil || store.saved != nil {
		t.Fatal("foreign provenance must never be overwritten")
	}
	store.existing = nil
	store.err = errors.New("database unavailable")
	if err := upsertAgentMemoryTimeline(context.Background(), store, scope, "doc", "safe", time.Now()); err == nil {
		t.Fatal("database failure must propagate")
	}
}

func TestAgentMemoryTimelineUnavailableServiceFailsClosed(t *testing.T) {
	var service *LLMDrivenContextService
	scope := knowledge.AgentMemoryScope{TenantID: "tenant", WorkspaceID: "workspace", UserID: "owner", SessionID: "session"}
	if err := service.UpsertAgentMemoryTimeline(context.Background(), scope, "doc", "safe"); err == nil {
		t.Fatal("unconfigured service must not report a stored timeline")
	}
}
