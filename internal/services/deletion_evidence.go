package services

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

var (
	evidenceDirOnce     sync.Once
	evidenceDirResolved string
)

// DeletionEvidenceRecord 是删除验证结果的持久化形态。
//
// 为什么需要落盘：证明接口此前返回写死的计数与 mock 哈希，看上去“验证通过”，
// 实际没有任何一次真实验证。删除执行完就把逐存储结果写下来，证明接口只读这份
// 记录，做不到就返回“没有记录”，不再编造。
type DeletionEvidenceRecord struct {
	SessionID          string                        `json:"session_id"`
	UserID             string                        `json:"user_id"`
	VerificationID     string                        `json:"verification_id"`
	VerifiedAt         time.Time                     `json:"verified_at"`
	Complete           bool                          `json:"complete"`
	ControlScopeStatus string                        `json:"control_scope_status"`
	ScopeSHA256        string                        `json:"scope_sha256"`
	EvidenceSHA256     string                        `json:"evidence_sha256"`
	Stores             []DeletionEvidenceStoreResult `json:"stores"`
}

// DeletionEvidenceStoreResult 单个存储在删除时刻的实测状态。
type DeletionEvidenceStoreResult struct {
	Name        string `json:"name"`
	Status      string `json:"status"`
	Before      int64  `json:"before"`
	Deleted     int64  `json:"deleted"`
	After       int64  `json:"after"`
	Error       string `json:"error,omitempty"`
	Verified    bool   `json:"verified"`
	ContentHash string `json:"content_hash,omitempty"`
}

// deletionEvidenceDir 解析证据目录，只解析一次并缓存，保证写方与读方指向同一处。
//
// 容器里 /app/data 属于 root，进程以 appuser 运行，直接写入会 permission denied。
// 因此按优先级探测可写目录：环境变量 → ./data → 临时目录，谁先可写用谁。
func deletionEvidenceDir() string {
	evidenceDirOnce.Do(func() {
		candidates := make([]string, 0, 3)
		if dir := strings.TrimSpace(os.Getenv("DELETION_EVIDENCE_DIR")); dir != "" {
			candidates = append(candidates, dir)
		}
		candidates = append(candidates,
			filepath.Join("data", "deletion_evidence"),
			filepath.Join(os.TempDir(), "context-keeper", "deletion_evidence"))

		for _, dir := range candidates {
			if err := os.MkdirAll(dir, 0o755); err != nil {
				continue
			}
			probe := filepath.Join(dir, ".write_probe")
			if err := os.WriteFile(probe, []byte("ok"), 0o644); err != nil {
				continue
			}
			_ = os.Remove(probe)
			evidenceDirResolved = dir
			return
		}
		evidenceDirResolved = filepath.Join(os.TempDir(), "context-keeper", "deletion_evidence")
		_ = os.MkdirAll(evidenceDirResolved, 0o755)
	})
	return evidenceDirResolved
}

func deletionEvidencePath(sessionID string) string {
	safe := strings.NewReplacer("/", "_", "\\", "_", "..", "_").Replace(sessionID)
	return filepath.Join(deletionEvidenceDir(), safe+".json")
}

// RecordDeletionEvidence 把一次删除结果写成可复核记录。
// 失败也记录：证明接口需要能如实显示“某存储未删干净”，而不是只保留成功样本。
func RecordDeletionEvidence(result *SessionDeletionResult) error {
	if result == nil || result.SessionID == "" {
		return fmt.Errorf("deletion result is empty")
	}
	record := DeletionEvidenceRecord{
		SessionID:          result.SessionID,
		UserID:             result.UserID,
		VerificationID:     result.VerificationID,
		VerifiedAt:         result.VerifiedAt,
		Complete:           result.Complete,
		ControlScopeStatus: result.ControlScopeStatus,
		ScopeSHA256:        result.ScopeSHA256,
		EvidenceSHA256:     result.EvidenceSHA256,
	}
	if record.VerifiedAt.IsZero() {
		record.VerifiedAt = time.Now().UTC()
	}
	for _, store := range result.Stores {
		record.Stores = append(record.Stores, DeletionEvidenceStoreResult{
			Name:     store.Store,
			Status:   store.Status,
			Before:   store.Before,
			Deleted:  store.Deleted,
			After:    store.After,
			Error:    store.Error,
			Verified: store.Status == "deleted" && store.After == 0,
		})
	}

	path := deletionEvidencePath(result.SessionID)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return fmt.Errorf("create evidence dir: %w", err)
	}
	payload, err := json.MarshalIndent(record, "", "  ")
	if err != nil {
		return fmt.Errorf("encode evidence: %w", err)
	}
	// 先写临时文件再 rename，避免读方看到写了一半的 JSON。
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, payload, 0o644); err != nil {
		return fmt.Errorf("write evidence: %w", err)
	}
	if err := os.Rename(tmp, path); err != nil {
		return fmt.Errorf("commit evidence: %w", err)
	}
	return nil
}

// LoadDeletionEvidence 读取某会话的删除验证记录；没有记录返回 os.ErrNotExist。
func LoadDeletionEvidence(sessionID string) (*DeletionEvidenceRecord, error) {
	payload, err := os.ReadFile(deletionEvidencePath(sessionID))
	if err != nil {
		return nil, err
	}
	var record DeletionEvidenceRecord
	if err := json.Unmarshal(payload, &record); err != nil {
		return nil, fmt.Errorf("decode evidence: %w", err)
	}
	return &record, nil
}
