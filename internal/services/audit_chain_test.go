package services

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestAuditChainAppendsAndVerifies(t *testing.T) {
	path := filepath.Join(t.TempDir(), "audit", "events.jsonl")
	chain, err := NewAuditChain(path)
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	first, err := chain.Append(map[string]any{"trace_id": "trace-1", "event": "delete"})
	if err != nil || len(first) != 64 {
		t.Fatalf("first Append() = %q, %v", first, err)
	}
	second, err := chain.Append(map[string]any{"trace_id": "trace-2", "event": "delete"})
	if err != nil || len(second) != 64 || first == second {
		t.Fatalf("second Append() = %q, %v", second, err)
	}
	if err := chain.Verify(); err != nil {
		t.Fatalf("Verify() error = %v", err)
	}
}

func TestAuditChainDetectsTampering(t *testing.T) {
	path := filepath.Join(t.TempDir(), "events.jsonl")
	chain, err := NewAuditChain(path)
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	if _, err := chain.Append(map[string]string{"event": "delete"}); err != nil {
		t.Fatalf("Append() error = %v", err)
	}
	contents, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("ReadFile() error = %v", err)
	}
	if err := os.WriteFile(path, []byte(strings.Replace(string(contents), "delete", "altered", 1)), 0o600); err != nil {
		t.Fatalf("WriteFile() error = %v", err)
	}
	if err := chain.Verify(); err == nil {
		t.Fatal("Verify() accepted a tampered entry")
	}
}

func TestAuditChainVerifySummaryReportsScaleAndHead(t *testing.T) {
	path := filepath.Join(t.TempDir(), "audit", "events.jsonl")
	chain, err := NewAuditChain(path)
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	if _, err := chain.Append(map[string]any{"trace_id": "trace-1", "stage": "memory_ingest"}); err != nil {
		t.Fatalf("first Append() error = %v", err)
	}
	head, err := chain.Append(map[string]any{"trace_id": "trace-2", "stage": "memory_retrieve"})
	if err != nil {
		t.Fatalf("second Append() error = %v", err)
	}

	summary, err := chain.VerifySummary()
	if err != nil {
		t.Fatalf("VerifySummary() error = %v", err)
	}
	if summary.Entries != 2 {
		t.Fatalf("Entries = %d, want 2", summary.Entries)
	}
	if summary.HeadHash != head {
		t.Fatalf("HeadHash = %q, want %q", summary.HeadHash, head)
	}
	if summary.LastRecord.IsZero() {
		t.Fatal("LastRecord 未记录，页面无法显示最后写入时间")
	}

	// 空链也必须给出 0 条而不是报错。
	empty, err := NewAuditChain(filepath.Join(t.TempDir(), "missing.jsonl"))
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	emptySummary, err := empty.VerifySummary()
	if err != nil || emptySummary.Entries != 0 || emptySummary.HeadHash != "" {
		t.Fatalf("空链摘要 = %+v, %v", emptySummary, err)
	}
}

func TestAuditChainVerifySummaryReportsBrokenEntry(t *testing.T) {
	path := filepath.Join(t.TempDir(), "events.jsonl")
	chain, err := NewAuditChain(path)
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	for _, stage := range []string{"memory_ingest", "memory_retrieve", "memory_output_redact"} {
		if _, err := chain.Append(map[string]string{"stage": stage}); err != nil {
			t.Fatalf("Append() error = %v", err)
		}
	}
	contents, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("ReadFile() error = %v", err)
	}
	if err := os.WriteFile(path, []byte(strings.Replace(string(contents), "memory_retrieve", "memory_altered", 1)), 0o600); err != nil {
		t.Fatalf("WriteFile() error = %v", err)
	}

	if _, err := chain.VerifySummary(); err == nil {
		t.Fatal("VerifySummary() 接受了被改动的条目")
	} else if !strings.Contains(err.Error(), "entry 2") {
		t.Fatalf("错误信息应带行号，实际 %v", err)
	}
}

func TestAuditChainVerifyAcceptsMissingFile(t *testing.T) {
	// 全新部署还没有任何审计事件时，空链必须验证通过，否则审计页会一直 500。
	path := filepath.Join(t.TempDir(), "audit", "events.jsonl")
	chain, err := NewAuditChain(path)
	if err != nil {
		t.Fatalf("NewAuditChain() error = %v", err)
	}
	if err := chain.Verify(); err != nil {
		t.Fatalf("Verify() on missing chain = %v, want nil", err)
	}
	if err := chain.ValidateWritable(); err != nil {
		t.Fatalf("ValidateWritable() on missing chain = %v, want nil", err)
	}
}
