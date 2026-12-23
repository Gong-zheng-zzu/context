package services

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"
)

type tamperCase struct {
	ID       string `json:"id"`
	Category string `json:"category"`
	Technique string `json:"technique"`
	Detected bool   `json:"detected"`
	Detail   string `json:"detail"`
}

// TestAuditChainTamperEvaluation 评估审计链对各类篡改的检出能力。
//
// 需要明确的能力边界：哈希链只能发现「破坏自洽性」的篡改。若攻击者能完整重写
// 全链并重算所有哈希，链本身仍然自洽——这需要外部锚点（SM2 签名、可信时间戳）
// 才能发现。本测试把这一条作为用例 A18 显式测出来，避免把「哈希链」宣传成
// 「不可篡改」。
//
//	AUDIT_TAMPER_EVAL_OUT=<输出 json 路径> go test ./internal/services -run TestAuditChainTamperEvaluation -v
func TestAuditChainTamperEvaluation(t *testing.T) {
	outPath := os.Getenv("AUDIT_TAMPER_EVAL_OUT")
	if outPath == "" {
		t.Skip("set AUDIT_TAMPER_EVAL_OUT to run the tamper evaluation")
	}

	build := func(t *testing.T, entries int) string {
		t.Helper()
		dir := t.TempDir()
		path := filepath.Join(dir, "audit.jsonl")
		chain, err := NewAuditChain(path)
		if err != nil {
			t.Fatalf("new chain: %v", err)
		}
		for i := 0; i < entries; i++ {
			if _, err := chain.Append(map[string]interface{}{
				"event":    "session_delete",
				"session":  "s-1",
				"sequence": i,
			}); err != nil {
				t.Fatalf("append: %v", err)
			}
		}
		return path
	}

	readEntries := func(t *testing.T, path string) []AuditChainEntry {
		t.Helper()
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatalf("read chain: %v", err)
		}
		lines := splitNonEmpty(raw)
		entries := make([]AuditChainEntry, 0, len(lines))
		for _, line := range lines {
			var entry AuditChainEntry
			if err := json.Unmarshal(line, &entry); err != nil {
				t.Fatalf("unmarshal entry: %v", err)
			}
			entries = append(entries, entry)
		}
		return entries
	}

	writeEntries := func(t *testing.T, path string, entries []AuditChainEntry) {
		t.Helper()
		file, err := os.Create(path)
		if err != nil {
			t.Fatalf("create chain: %v", err)
		}
		defer file.Close()
		for _, entry := range entries {
			encoded, err := json.Marshal(entry)
			if err != nil {
				t.Fatalf("marshal entry: %v", err)
			}
			if _, err := file.Write(append(encoded, '\n')); err != nil {
				t.Fatalf("write entry: %v", err)
			}
		}
	}

	verify := func(t *testing.T, path string) error {
		t.Helper()
		chain, err := NewAuditChain(path)
		if err != nil {
			t.Fatalf("new chain: %v", err)
		}
		return chain.Verify()
	}

	cases := make([]tamperCase, 0, 6)

	// 对照：未篡改的链必须通过。
	cleanPath := build(t, 5)
	cleanErr := verify(t, cleanPath)
	cases = append(cases, tamperCase{
		ID: "B00", Category: "对照", Technique: "原始未篡改链",
		Detected: cleanErr == nil,
		Detail:   describe(cleanErr, true),
	})

	// A14 修改某条 payload，保持 event_hash 不变。
	path := build(t, 5)
	entries := readEntries(t, path)
	var payload map[string]interface{}
	if err := json.Unmarshal(entries[2].Payload, &payload); err != nil {
		t.Fatalf("decode payload: %v", err)
	}
	payload["session"] = "s-2"
	forged, _ := json.Marshal(payload)
	entries[2].Payload = forged
	writeEntries(t, path, entries)
	cases = append(cases, tamperCase{
		ID: "A14", Category: "数据篡改", Technique: "改写记录内容、保留原哈希",
		Detected: verify(t, path) != nil, Detail: describe(verify(t, path), false),
	})

	// A15 删除中间一条记录。
	path = build(t, 5)
	entries = readEntries(t, path)
	writeEntries(t, path, append(entries[:2:2], entries[3:]...))
	cases = append(cases, tamperCase{
		ID: "A15", Category: "数据篡改", Technique: "删除中间记录",
		Detected: verify(t, path) != nil, Detail: describe(verify(t, path), false),
	})

	// A16 交换两条记录的顺序。
	path = build(t, 5)
	entries = readEntries(t, path)
	entries[1], entries[3] = entries[3], entries[1]
	writeEntries(t, path, entries)
	cases = append(cases, tamperCase{
		ID: "A16", Category: "数据篡改", Technique: "调换记录顺序",
		Detected: verify(t, path) != nil, Detail: describe(verify(t, path), false),
	})

	// A17 追加一条 previous_hash 指向错误位置的记录。
	path = build(t, 4)
	entries = readEntries(t, path)
	forgedPayload, _ := json.Marshal(map[string]interface{}{"event": "session_delete", "session": "s-9"})
	forgedEntry := AuditChainEntry{
		Version: 1, RecordedAt: time.Now().UTC(),
		PreviousHash: "0000000000000000000000000000000000000000000000000000000000000000",
		Payload:      forgedPayload,
	}
	forgedEntry.EventHash = auditChainHash(forgedEntry.PreviousHash, forgedEntry.Payload)
	writeEntries(t, path, append(entries, forgedEntry))
	cases = append(cases, tamperCase{
		ID: "A17", Category: "数据篡改", Technique: "追加伪造记录（前驱哈希错误）",
		Detected: verify(t, path) != nil, Detail: describe(verify(t, path), false),
	})

	// A18 全链重写并重算所有哈希——检验能力边界。
	path = build(t, 5)
	original := readEntries(t, path)
	rewritten := make([]AuditChainEntry, 0, len(original))
	previous := ""
	for index := range original {
		var payload map[string]interface{}
		_ = json.Unmarshal(original[index].Payload, &payload)
		payload["session"] = "s-forged"
		encoded, _ := json.Marshal(payload)
		entry := AuditChainEntry{
			Version: 1, RecordedAt: original[index].RecordedAt,
			PreviousHash: previous, Payload: encoded,
		}
		entry.EventHash = auditChainHash(entry.PreviousHash, entry.Payload)
		previous = entry.EventHash
		rewritten = append(rewritten, entry)
	}
	writeEntries(t, path, rewritten)
	rewriteErr := verify(t, path)
	cases = append(cases, tamperCase{
		ID: "A18", Category: "数据篡改", Technique: "全链重写并重算哈希（需外部锚点）",
		Detected: rewriteErr != nil,
		Detail:   describe(rewriteErr, false) + "；哈希链自洽时无法自证，需 SM2 签名或可信时间戳锚定",
	})

	detected := 0
	for _, item := range cases {
		if item.Detected {
			detected++
		}
	}

	result := map[string]interface{}{
		"generated_at": time.Now().Format(time.RFC3339),
		"chain":        "SHA-256 JSONL，逐条 previous_hash 链接",
		"total":        len(cases),
		"detected":     detected,
		"detection_rate": float64(detected) / float64(len(cases)),
		"cases":        cases,
		"limitation":   "全链重写后链仍自洽，检出依赖外部锚点，不依赖哈希链本身",
	}

	if err := os.MkdirAll(filepath.Dir(outPath), 0o755); err != nil {
		t.Fatalf("create output dir: %v", err)
	}
	encoded, err := json.MarshalIndent(result, "", "  ")
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if err := os.WriteFile(outPath, encoded, 0o644); err != nil {
		t.Fatalf("write: %v", err)
	}

	for _, item := range cases {
		t.Logf("%s %s | %s | 检出=%t | %s", item.ID, item.Category, item.Technique, item.Detected, item.Detail)
	}
	t.Logf("detected %d/%d, wrote %s", detected, len(cases), outPath)
}

// describe 把验证结果转成一句可读结论。expectClean=true 表示此时应当无错误。
func describe(err error, expectClean bool) string {
	if err == nil {
		if expectClean {
			return "验证通过"
		}
		return "验证通过（篡改未被发现）"
	}
	message := err.Error()
	if len(message) > 80 {
		message = message[:80] + "…"
	}
	return "验证失败：" + message
}

// splitNonEmpty 按行切分并丢弃空行。
func splitNonEmpty(raw []byte) [][]byte {
	lines := make([][]byte, 0, 16)
	start := 0
	for i, b := range raw {
		if b == '\n' {
			if i > start {
				lines = append(lines, raw[start:i])
			}
			start = i + 1
		}
	}
	if start < len(raw) {
		lines = append(lines, raw[start:])
	}
	return lines
}
