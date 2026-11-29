package services

import (
	"context"
	"errors"
	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"testing"
	"time"
)

func agentTestSource(source string, scope knowledge.AgentMemoryScope, doc, content string) agentMemorySource {
	return func(context.Context, knowledge.AgentMemoryScope, string, int) ([]SourcedCandidate, error) {
		metadata := agentCandidateMetadata(scope, content)
		if source == "graph_2hop" {
			metadata["graph_path"] = knowledge.AgentMemoryGraphHit{DocID: doc, Scope: scope, PathLength: 0, PathNodes: []map[string]interface{}{agentCandidateMetadata(scope, content)}, PathEdges: []map[string]interface{}{}}
		}
		return []SourcedCandidate{{DocID: doc, Content: content, Source: source, Score: 1, Metadata: metadata}}, nil
	}
}
func TestAgentMemoryRRFUsesThreeIndependentSourcesAndUniqueDocIDs(t *testing.T) {
	scope := knowledge.AgentMemoryScope{TenantID: "t", WorkspaceID: "w", UserID: "u", SessionID: "s"}
	sources := map[string]agentMemorySource{}
	for _, name := range agentMemorySources {
		sources[name] = agentTestSource(name, scope, "doc", "alpha")
	}
	response, err := retrieveAgentMemorySources(context.Background(), scope, "alpha", 5, time.Second, sources)
	if err != nil {
		t.Fatal(err)
	}
	if response.RetrievalMetadata["retrieval_fusion_mode"] != "rrf_3_sources" || len(response.Contexts) != 1 {
		t.Fatalf("bad fusion %#v", response)
	}
	ranks := response.RetrievalMetadata["source_rankings"].(map[string]map[string]int)
	for _, name := range agentMemorySources {
		if ranks[name]["doc"] != 1 {
			t.Fatalf("missing rank %s", name)
		}
	}
	if response.RetrievalMetadata["retrieval_source_contract"] != "agent_memory_v1" {
		t.Fatal("missing version")
	}
}
func TestAgentMemoryRRFEmptyTimeoutAndErrorAreExplicit(t *testing.T) {
	scope := knowledge.AgentMemoryScope{TenantID: "t", WorkspaceID: "w", UserID: "u", SessionID: "s"}
	for _, failed := range []string{"empty", "error", "timeout"} {
		t.Run(failed, func(t *testing.T) {
			sources := map[string]agentMemorySource{"vector": agentTestSource("vector", scope, "d", "alpha"), "bm25": agentTestSource("bm25", scope, "d", "alpha"), "graph_2hop": func(ctx context.Context, _ knowledge.AgentMemoryScope, _ string, _ int) ([]SourcedCandidate, error) {
				switch failed {
				case "error":
					return nil, errors.New("failed")
				case "timeout":
					<-ctx.Done()
					return nil, ctx.Err()
				default:
					return nil, nil
				}
			}}
			response, err := retrieveAgentMemorySources(context.Background(), scope, "alpha", 5, 20*time.Millisecond, sources)
			if err != nil {
				t.Fatal(err)
			}
			if response.RetrievalMetadata["retrieval_fusion_mode"] != "rrf_2_sources" {
				t.Fatalf("false three source %#v", response.RetrievalMetadata)
			}
			if response.RetrievalMetadata["source_statuses"].(map[string]string)["graph_2hop"] == "success" {
				t.Fatal("failed lane marked success")
			}
		})
	}
}
func TestAgentMemoryRRFRejectsForeignCandidatesAndDifferentTextVersions(t *testing.T) {
	scope := knowledge.AgentMemoryScope{TenantID: "t", WorkspaceID: "w", UserID: "u", SessionID: "s"}
	foreign := scope
	foreign.TenantID = "foreign"
	response, err := retrieveAgentMemorySources(context.Background(), scope, "alpha", 5, time.Second, map[string]agentMemorySource{"vector": agentTestSource("vector", foreign, "d", "alpha")})
	if err != nil {
		t.Fatal(err)
	}
	if len(response.Contexts) != 0 {
		t.Fatal("foreign scope leaked")
	}
	response, err = retrieveAgentMemorySources(context.Background(), scope, "alpha", 5, time.Second, map[string]agentMemorySource{"vector": agentTestSource("vector", scope, "d", "one"), "bm25": agentTestSource("bm25", scope, "d", "two")})
	if err != nil {
		t.Fatal(err)
	}
	if len(response.Contexts) != 0 {
		t.Fatal("inconsistent corpus versions fused")
	}
}
func TestAgentMemoryRRFRejectsMissingAuthenticatedScope(t *testing.T) {
	if _, err := retrieveAgentMemorySources(context.Background(), knowledge.AgentMemoryScope{}, "alpha", 5, time.Second, nil); err == nil {
		t.Fatal("empty scope accepted")
	}
}
