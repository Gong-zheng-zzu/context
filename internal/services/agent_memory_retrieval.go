package services

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"math"
	"sort"
	"time"

	"github.com/contextkeeper/service/internal/engines/bm25"
	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"github.com/contextkeeper/service/internal/models"
)

var agentMemorySources = []string{"vector", "bm25", "graph_2hop"}

type agentMemorySource func(context.Context, knowledge.AgentMemoryScope, string, int) ([]SourcedCandidate, error)

func agentCandidateMetadata(scope knowledge.AgentMemoryScope, content string) map[string]interface{} {
	digest := sha256.Sum256([]byte(content))
	return map[string]interface{}{"tenant_id": scope.TenantID, "workspace_id": scope.WorkspaceID, "user_id": scope.UserID, "session_id": scope.SessionID, "content_sha256": hex.EncodeToString(digest[:])}
}

func candidateMatchesAgentScope(candidate SourcedCandidate, scope knowledge.AgentMemoryScope) bool {
	if candidate.DocID == "" || math.IsNaN(candidate.Score) || math.IsInf(candidate.Score, 0) {
		return false
	}
	expected := agentCandidateMetadata(scope, candidate.Content)
	for key, value := range expected {
		if candidate.Metadata[key] != value {
			return false
		}
	}
	if candidate.Source == "graph_2hop" {
		path, ok := candidate.Metadata["graph_path"].(knowledge.AgentMemoryGraphHit)
		if !ok || path.DocID != candidate.DocID || path.Scope != scope || path.PathLength < 0 || path.PathLength > 2 || len(path.PathNodes) != int(path.PathLength)+1 || len(path.PathEdges) != int(path.PathLength) {
			return false
		}
		for _, fields := range append(append([]map[string]interface{}{}, path.PathNodes...), path.PathEdges...) {
			for key, value := range map[string]string{"tenant_id": scope.TenantID, "workspace_id": scope.WorkspaceID, "user_id": scope.UserID, "session_id": scope.SessionID} {
				if fields[key] != value {
					return false
				}
			}
		}
	}
	return true
}

// RetrieveAgentMemory bypasses semantic-query rewriting, LLM synthesis and the
// legacy timeline lane. Each of the three sources receives the exact query,
// identical server-owned scope and candidate limit.
func (lds *LLMDrivenContextService) RetrieveAgentMemory(ctx context.Context, req models.RetrieveContextRequest) (models.ContextResponse, error) {
	if lds == nil || lds.contextService == nil {
		return models.ContextResponse{}, errors.New("context service unavailable")
	}
	scope := knowledge.AgentMemoryScope{UserID: req.UserID, SessionID: req.SessionID}
	scope.TenantID, _ = ctx.Value("tenant_id").(string)
	scope.WorkspaceID, _ = ctx.Value("workspace_id").(string)
	if err := scope.Validate(); err != nil {
		return models.ContextResponse{}, err
	}
	sources := map[string]agentMemorySource{}
	if vector := lds.contextService.GetVectorStore(); vector != nil {
		sources["vector"] = func(ctx context.Context, scope knowledge.AgentMemoryScope, query string, limit int) ([]SourcedCandidate, error) {
			results, err := vector.SearchByText(ctx, query, &models.SearchOptions{Limit: limit, UserID: scope.UserID, SessionID: scope.SessionID, SkipThreshold: true, ExtraFilters: map[string]interface{}{"tenant_id": scope.TenantID, "workspace_id": scope.WorkspaceID}})
			if err != nil {
				return nil, err
			}
			rows := make([]SourcedCandidate, 0, len(results))
			for _, row := range results {
				docID, _ := row.Fields["doc_id"].(string)
				content, _ := row.Fields["content"].(string)
				metadata := agentCandidateMetadata(scope, content)
				// The backend must return its actual namespace. Do not fabricate scope
				// from the request if an adapter ignored one of the payload filters.
				for _, key := range []string{"tenant_id", "workspace_id", "user_id", "session_id"} {
					metadata[key] = row.Fields[key]
				}
				rows = append(rows, SourcedCandidate{DocID: docID, Content: content, Score: row.Score, Source: "vector", Metadata: metadata})
			}
			return rows, nil
		}
	}
	if index := lds.BM25Index(); index != nil {
		sources["bm25"] = func(ctx context.Context, scope knowledge.AgentMemoryScope, query string, limit int) ([]SourcedCandidate, error) {
			results := index.Search(ctx, bm25.SearchRequest{Query: query, TenantID: scope.TenantID, WorkspaceID: scope.WorkspaceID, UserID: scope.UserID, SessionID: scope.SessionID, Limit: limit})
			rows := make([]SourcedCandidate, 0, len(results))
			for _, row := range results {
				rows = append(rows, SourcedCandidate{DocID: row.DocID, Content: row.Content, Score: row.Score, Source: "bm25", Metadata: agentCandidateMetadata(scope, row.Content)})
			}
			return rows, ctx.Err()
		}
	}
	sources["graph_2hop"] = func(ctx context.Context, scope knowledge.AgentMemoryScope, query string, limit int) ([]SourcedCandidate, error) {
		engine, err := lds.contextService.GetKnowledgeEngine()
		if err != nil {
			return nil, err
		}
		defer engine.Close(ctx)
		results, err := engine.SearchAgentMemory2Hop(ctx, scope, query, limit)
		if err != nil {
			return nil, err
		}
		rows := make([]SourcedCandidate, 0, len(results))
		for _, row := range results {
			metadata := agentCandidateMetadata(row.Scope, row.Content)
			metadata["content_sha256"] = row.ContentSHA256
			metadata["graph_path"] = row
			rows = append(rows, SourcedCandidate{DocID: row.DocID, Content: row.Content, Score: row.Score, Source: "graph_2hop", Metadata: metadata})
		}
		return rows, nil
	}
	for name, source := range sources {
		if lds.memoryVisibility == nil {
			continue
		}
		original := source
		sources[name] = func(ctx context.Context, scope knowledge.AgentMemoryScope, query string, limit int) ([]SourcedCandidate, error) {
			rows, err := original(ctx, scope, query, limit)
			if err != nil {
				return nil, err
			}
			approved := make([]SourcedCandidate, 0, len(rows))
			for _, row := range rows {
				hash, _ := row.Metadata["content_sha256"].(string)
				if lds.memoryVisibility(ctx, scope, row.DocID, hash) {
					row.Metadata["approval_status"] = "approved"
					row.Metadata["memory_governance"] = "persistent_approval_gate"
					approved = append(approved, row)
				}
			}
			return approved, nil
		}
	}
	response, err := retrieveAgentMemorySources(ctx, scope, req.Query, req.Limit, 5*time.Second, sources)
	if response.RetrievalMetadata != nil {
		response.RetrievalMetadata["memory_governance"] = "legacy_unmanaged"
		if lds.memoryVisibility != nil {
			response.RetrievalMetadata["memory_governance"] = "persistent_approval_gate"
		}
	}
	return response, err
}

// SetMemoryVisibility must be called during initialization, before serving.
func (lds *LLMDrivenContextService) SetMemoryVisibility(verify func(context.Context, knowledge.AgentMemoryScope, string, string) bool) {
	lds.memoryVisibility = verify
}

// UpsertAgentMemoryGraph is called only after the input security decision and
// durable write, with final redacted text and scope obtained by the API server.
func (lds *LLMDrivenContextService) UpsertAgentMemoryGraph(ctx context.Context, scope knowledge.AgentMemoryScope, docID, content string) error {
	if lds == nil || lds.contextService == nil {
		return errors.New("context service unavailable")
	}
	if err := scope.Validate(); err != nil {
		return err
	}
	engine, err := lds.contextService.GetKnowledgeEngine()
	if err != nil {
		return err
	}
	defer engine.Close(ctx)
	return engine.UpsertAgentMemoryDocument(ctx, scope, docID, content)
}

type agentSourceResult struct {
	source     string
	candidates []SourcedCandidate
	err        error
	latency    float64
}

func retrieveAgentMemorySources(ctx context.Context, scope knowledge.AgentMemoryScope, query string, limit int, timeout time.Duration, sources map[string]agentMemorySource) (models.ContextResponse, error) {
	if err := scope.Validate(); err != nil {
		return models.ContextResponse{}, err
	}
	if limit <= 0 || limit > 50 {
		limit = 10
	}
	if timeout <= 0 {
		timeout = 5 * time.Second
	}
	started := time.Now()
	searchCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	statuses := map[string]string{}
	latencies := map[string]float64{}
	reasons := map[string]string{}
	rankings := map[string]map[string]int{}
	counts := map[string]int{}
	sourceHashes := map[string]map[string]string{}
	pending := map[string]bool{}
	candidates := []SourcedCandidate{}
	paths := map[string]interface{}{}
	done := make(chan agentSourceResult, len(agentMemorySources))
	const poolLimit = 30
	for _, name := range agentMemorySources {
		statuses[name] = "unavailable"
		latencies[name] = 0
		rankings[name] = map[string]int{}
		sourceHashes[name] = map[string]string{}
		counts[name] = 0
		source := sources[name]
		if source == nil {
			reasons[name] = "source_not_configured"
			continue
		}
		pending[name] = true
		go func(name string, source agentMemorySource) {
			start := time.Now()
			rows, err := source(searchCtx, scope, query, poolLimit)
			done <- agentSourceResult{source: name, candidates: rows, err: err, latency: float64(time.Since(start).Microseconds()) / 1000}
		}(name, source)
	}
	for len(pending) > 0 {
		select {
		case result := <-done:
			if !pending[result.source] {
				continue
			}
			delete(pending, result.source)
			latencies[result.source] = result.latency
			if result.err != nil {
				statuses[result.source] = "error"
				reasons[result.source] = "source_request_failed"
				if errors.Is(result.err, context.DeadlineExceeded) || errors.Is(result.err, context.Canceled) {
					statuses[result.source] = "timeout"
					reasons[result.source] = "source_deadline_exceeded"
				}
				continue
			}
			accepted := 0
			for _, candidate := range result.candidates {
				candidate.Source = result.source
				if candidateMatchesAgentScope(candidate, scope) {
					candidates = append(candidates, candidate)
					accepted++
				} else {
					reasons[result.source] = "candidate_scope_hash_or_score_rejected"
				}
			}
			if accepted > 0 {
				statuses[result.source] = "success"
			} else {
				statuses[result.source] = "empty"
				if reasons[result.source] == "" {
					reasons[result.source] = "source_returned_no_candidates"
				}
			}
		case <-searchCtx.Done():
			for name := range pending {
				statuses[name] = "timeout"
				latencies[name] = float64(time.Since(started).Microseconds()) / 1000
				reasons[name] = "source_deadline_exceeded"
				delete(pending, name)
			}
		}
	}
	// Equal doc_id with different text is a replica-consistency failure, not an
	// opportunity to choose whichever lane happened to finish first.
	hashes := map[string]string{}
	conflicts := map[string]bool{}
	for _, candidate := range candidates {
		hash := candidate.Metadata["content_sha256"].(string)
		if existing, ok := hashes[candidate.DocID]; ok && existing != hash {
			conflicts[candidate.DocID] = true
		}
		hashes[candidate.DocID] = hash
	}
	clean := []SourcedCandidate{}
	for _, candidate := range candidates {
		if conflicts[candidate.DocID] {
			reasons[candidate.Source] = "cross_source_content_hash_mismatch"
			continue
		}
		clean = append(clean, candidate)
		sourceHashes[candidate.Source][candidate.DocID] = hashes[candidate.DocID]
		if path, ok := candidate.Metadata["graph_path"]; ok {
			paths[candidate.DocID] = path
		}
	}
	// graph_2hop 权重曾试降到 0.5：在同一份 rankings 上与等权做配对比较，
	// Hit@5 差异为 +0.00 pp（独中 4 : 4，p=1），降权既不改善也不损害，
	// 因此维持等权，避免引入无收益的调参自由度。
	cfg := RRFConfig{K: 60, Enabled: true, SourceWeights: map[string]float64{"vector": 1, "bm25": 1, "graph_2hop": 1}}
	fused, _ := Fuse(clean, cfg)
	// Fuse preserves the legacy implementation. Canonical summation here avoids
	// map iteration changing floating-point ties in reproducible source ablations.
	// 求和必须带权重，否则 Fuse 里的权重会被这里的重算覆盖掉。
	for index := range fused {
		fused[index].Score = 0
		for _, source := range agentMemorySources {
			if rank, ok := fused[index].SourceRanks[source]; ok {
				fused[index].Score += cfg.SourceWeights[source] / (60 + float64(rank))
			}
		}
	}
	sort.Slice(fused, func(i, j int) bool {
		if fused[i].Score == fused[j].Score {
			return fused[i].DocID < fused[j].DocID
		}
		return fused[i].Score > fused[j].Score
	})
	for _, candidate := range fused {
		for source, rank := range candidate.SourceRanks {
			rankings[source][candidate.DocID] = rank
		}
	}
	active := []string{}
	empty := []string{}
	for _, name := range agentMemorySources {
		counts[name] = len(rankings[name])
		if counts[name] > 0 {
			active = append(active, name)
		} else {
			empty = append(empty, name)
			if statuses[name] == "success" {
				statuses[name] = "empty"
			}
		}
	}
	mode := "no_evidence"
	switch len(active) {
	case 1:
		mode = active[0] + "_only_fallback"
	case 2:
		mode = "rrf_2_sources"
	case 3:
		mode = "rrf_3_sources"
	}
	wall := float64(time.Since(started).Microseconds()) / 1000
	metadata := map[string]interface{}{"retrieval_source_contract": "agent_memory_v1", "retrieval_execution_path": "direct_agent_rrf", "retrieval_fusion_mode": mode, "retrieval_contract_fusion_mode": mode, "retrieval_contract_execution_status": "executed", "source_statuses": statuses, "source_latency_ms": latencies, "source_rankings": rankings, "source_candidate_counts": counts, "source_content_hashes": sourceHashes, "wall_clock_latency_ms": wall, "fallback_reasons": reasons, "active_sources": active, "empty_sources": empty, "graph_paths": paths, "graph_implementation": "neo4j_bounded_traversal", "graph_max_hops": 2, "candidate_pool_limit": poolLimit, "rrf_k": 60, "rrf_weights": cfg.SourceWeights, "scope": scope, "risk_rerank_status": "not_run"}
	contractStatuses := map[string]interface{}{}
	for _, name := range agentMemorySources {
		contractStatuses[name] = statuses[name]
	}
	metadata["retrieval_contract_sources"] = contractStatuses
	rows := make([]models.ContextItem, 0, limit)
	for _, candidate := range fused {
		if len(rows) >= limit {
			break
		}
		itemMetadata := agentCandidateMetadata(scope, candidate.Content)
		itemMetadata["doc_id"] = candidate.DocID
		itemMetadata["rrf_score"] = candidate.Score
		itemMetadata["rrf_sources"] = candidate.Sources
		itemMetadata["rrf_ranks"] = candidate.SourceRanks
		itemMetadata["retrieval_source_contract"] = "agent_memory_v1"
		itemMetadata["retrieval_contract_execution_status"] = "executed"
		itemMetadata["retrieval_fusion_mode"] = mode
		itemMetadata["source_statuses"] = statuses
		itemMetadata["source_latency_ms"] = latencies
		itemMetadata["wall_clock_latency_ms"] = wall
		if path, ok := paths[candidate.DocID]; ok {
			itemMetadata["graph_path"] = path
		}
		sort.Strings(candidate.Sources)
		rows = append(rows, models.ContextItem{DocID: candidate.DocID, ID: candidate.DocID, Content: candidate.Content, Score: float32(candidate.Score), Source: "agent_rrf", Metadata: itemMetadata})
	}
	return models.ContextResponse{Contexts: rows, RetrievedContexts: rows, RetrievalMetadata: metadata}, nil
}
