package api

import "testing"

func TestAgentMemoryContractPreservesExecutedThreeLaneEvidence(t *testing.T) {
	metadata := map[string]interface{}{
		"retrieval_source_contract":           "agent_memory_v1",
		"retrieval_execution_path":            "direct_agent_rrf",
		"retrieval_contract_execution_status": "executed",
		"retrieval_fusion_mode":               "rrf_3_sources",
		"source_statuses":                     map[string]string{"vector": "success", "bm25": "success", "graph_2hop": "success"},
		"source_latency_ms":                   map[string]float64{"vector": 4.5, "bm25": 0.2, "graph_2hop": 8.0},
	}
	normalized := normalizeRetrievalMetadata(metadata)
	annotateContractFusionMetadata(normalized)
	if normalized["retrieval_contract_execution_status"] != "executed" || normalized["retrieval_contract_fusion_mode"] != "rrf_3_sources" {
		t.Fatalf("executed generic retrieval was overwritten as compatibility: %#v", normalized)
	}
	if statuses := normalized["retrieval_contract_sources"].(map[string]interface{}); statuses["graph_2hop"] != "success" {
		t.Fatalf("real graph lane lost: %#v", statuses)
	}
}

func TestReplicaWriteSummaryDoesNotClaimAtomicSuccess(t *testing.T) {
	if got := memoryReplicaWriteStatus(true, true, "success", "failed"); got != "partial" {
		t.Fatalf("partial graph/timeline write reported %s", got)
	}
	if got := memoryReplicaWriteStatus(true, true, "success", "success"); got != "completed" {
		t.Fatalf("complete write reported %s", got)
	}
	if got := memoryReplicaWriteStatus(false, false, "not_requested", "not_requested"); got != "not_requested" {
		t.Fatalf("analysis request reported %s", got)
	}
}
