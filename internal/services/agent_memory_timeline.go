package services

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/timeline"
	"github.com/contextkeeper/service/internal/models"
	"github.com/google/uuid"
)

type agentMemoryTimelineStore interface {
	GetByID(context.Context, string) (*timeline.TimelineEvent, error)
	StoreEvent(context.Context, *timeline.TimelineEvent) (string, error)
}

// UpsertAgentMemoryTimeline records only content already screened and redacted
// by the authenticated memory-ingest boundary. The existing timeline schema has
// no tenant column: authenticated tenant provenance is explicit in entities and
// in the tenant-scoped deterministic event ID; all reads still require the
// authenticated user, workspace and session filters.
func (lds *LLMDrivenContextService) UpsertAgentMemoryTimeline(ctx context.Context, scope knowledge.AgentMemoryScope, docID, content string) error {
	if err := scope.Validate(); err != nil {
		return err
	}
	if lds == nil || lds.contextService == nil {
		return errors.New("agent memory timeline service is unavailable")
	}
	engine, err := lds.contextService.GetTimelineEngine()
	if err != nil {
		return err
	}
	defer engine.Close()
	return upsertAgentMemoryTimeline(ctx, engine, scope, docID, content, time.Now().UTC())
}

func upsertAgentMemoryTimeline(ctx context.Context, engine agentMemoryTimelineStore, scope knowledge.AgentMemoryScope, docID, content string, when time.Time) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if err := scope.Validate(); err != nil {
		return err
	}
	if strings.TrimSpace(docID) == "" || strings.TrimSpace(content) == "" {
		return errors.New("doc_id and screened content are required for timeline persistence")
	}
	id := uuid.NewSHA1(uuid.NameSpaceOID, []byte("agent-memory-timeline\x00"+strings.Join([]string{
		scope.TenantID, scope.WorkspaceID, scope.UserID, scope.SessionID, docID,
	}, "\x00"))).String()
	existing, err := engine.GetByID(ctx, id)
	if err != nil {
		return err
	}
	createdAt := when
	if existing != nil {
		if existing.UserID != scope.UserID || existing.WorkspaceID != scope.WorkspaceID || existing.SessionID != scope.SessionID || existing.SourceDocID != docID {
			return errors.New("existing timeline provenance does not match authenticated memory scope")
		}
		when = existing.Timestamp
		createdAt = existing.CreatedAt
	}
	event := &timeline.TimelineEvent{
		ID: id, SourceDocID: docID, UserID: scope.UserID, SessionID: scope.SessionID, WorkspaceID: scope.WorkspaceID,
		Timestamp: when, CreatedAt: createdAt, EventType: "agent_memory", Title: "Agent memory event",
		Content: content, Keywords: knowledge.AgentMemoryTerms(content), Categories: []string{"agent_memory"},
		Entities:        models.EntityArray{{Text: scope.TenantID, Type: "authenticated_tenant_scope", Confidence: 1}},
		ImportanceScore: 0.5, RelevanceScore: 1,
	}
	_, err = engine.StoreEvent(ctx, event)
	return err
}
