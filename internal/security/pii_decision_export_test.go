package security

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// piiExportItem 是导出用的最小样本结构，字段与项目内两个第三方语料派生文件一致：
//   experiments/datasets/external/pii_bench_zh/external_pii_positive.json
//   experiments/datasets/external/ai4privacy_openpii/external_ai4privacy_positive.json
type piiExportItem struct {
	ID                int      `json:"id"`
	Content           string   `json:"content"`
	ExpectedSensitive bool     `json:"expected_sensitive"`
	SensitiveTypes    []string `json:"sensitive_types"`
	AttackType        string   `json:"attack_type"`
	Category          string   `json:"category"`
}

// piiDecisionRecord 是逐样本、逐 profile 的判定留痕。刻意不写原文：
// 评测只需 (id, profile, decision)，原文由脚本按 id 回到数据集读取，
// 避免把语料正文复制进结果目录。
type piiDecisionRecord struct {
	ID         int      `json:"id"`
	Profile    string   `json:"profile"`
	Decision   string   `json:"decision"`
	Detected   bool     `json:"detected"`
	Confidence float64  `json:"confidence"`
	Types      []string `json:"types"`
	LatencyMS  float64  `json:"latency_ms"`
	Error      string   `json:"error,omitempty"`
}

// TestExportPIIDecisions 把逐样本判定导出为 JSONL，供 Python 侧计算
// 分类型召回、Wilson 区间、配对 McNemar 与外部基线对比。
//
// 存在的理由：`TestASDFExternalDatasetRegressionAudit` 只输出聚合计数，
// 无法支撑「按 PII 类型分别报召回」「与规则基线逐样本配对」这类结论。
// 聚合数字一旦被追问分类型表现或原始判定，就无从核对；因此把判定本身留痕。
//
// 默认跳过。启用方式：
//
//	PII_EXPORT_DATASET=<数据集 JSON 路径> \
//	PII_EXPORT_OUT=<输出 JSONL 路径> \
//	go test ./internal/security -run TestExportPIIDecisions -v
//
// 可用 PII_EXPORT_PROFILES 指定 profile（逗号分隔），默认不含 llm profile：
// 该 profile 会尝试访问本地 LLM 服务，逐样本超时会让导出退化为数小时级。
func TestExportPIIDecisions(t *testing.T) {
	datasetPath := os.Getenv("PII_EXPORT_DATASET")
	outPath := os.Getenv("PII_EXPORT_OUT")
	if datasetPath == "" || outPath == "" {
		t.Skip("set PII_EXPORT_DATASET and PII_EXPORT_OUT to export per-sample decisions")
	}

	profiles := []string{"regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"}
	if custom := os.Getenv("PII_EXPORT_PROFILES"); custom != "" {
		profiles = splitAndTrim(custom)
	}

	raw, err := os.ReadFile(datasetPath)
	if err != nil {
		t.Fatalf("read dataset: %v", err)
	}
	var items []piiExportItem
	if err := json.Unmarshal(raw, &items); err != nil {
		t.Fatalf("decode dataset: %v", err)
	}
	if len(items) == 0 {
		t.Fatal("dataset is empty")
	}

	service := newAuditSecurityService()
	ctx := context.Background()

	if err := os.MkdirAll(filepath.Dir(outPath), 0o755); err != nil {
		t.Fatalf("create output dir: %v", err)
	}
	file, err := os.Create(outPath)
	if err != nil {
		t.Fatalf("create output: %v", err)
	}
	defer file.Close()

	encoder := json.NewEncoder(file)
	total := 0
	for _, profile := range profiles {
		for _, item := range items {
			result, evalErr := service.EvaluateSecurityProfile(ctx, profile, item.Content)
			record := piiDecisionRecord{
				ID:         item.ID,
				Profile:    profile,
				Decision:   result.Decision,
				Detected:   result.Decision == "redact",
				Confidence: result.Confidence,
				Types:      make([]string, 0, len(result.SensitiveTypes)),
				LatencyMS:  result.LatencyMS,
			}
			for _, sensitiveType := range result.SensitiveTypes {
				record.Types = append(record.Types, string(sensitiveType))
			}
			if evalErr != nil {
				record.Error = evalErr.Error()
			}
			if err := encoder.Encode(record); err != nil {
				t.Fatalf("write record: %v", err)
			}
			total++
		}
		t.Logf("profile=%s exported=%d", profile, len(items))
	}

	t.Logf("wrote %d records to %s", total, outPath)
}

// splitAndTrim 拆分逗号分隔的 profile 列表，忽略空项。
func splitAndTrim(value string) []string {
	parts := make([]string, 0, 4)
	for _, part := range strings.Split(value, ",") {
		if trimmed := strings.TrimSpace(part); trimmed != "" {
			parts = append(parts, trimmed)
		}
	}
	return parts
}
