package security

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"testing"
)

// TestDiagnoseASDFEnglishRegression 定位「regex_only 命中、asdf 未命中」的具体文本差异。
// 默认跳过，设置 ASDF_DIAG_DATASET 后执行。
func TestDiagnoseASDFEnglishRegression(t *testing.T) {
	dataset := os.Getenv("ASDF_DIAG_DATASET")
	if dataset == "" {
		t.Skip("set ASDF_DIAG_DATASET to run the diagnostic")
	}

	raw, err := os.ReadFile(dataset)
	if err != nil {
		t.Fatalf("read dataset: %v", err)
	}
	var items []struct {
		ID            int      `json:"id"`
		Content       string   `json:"content"`
		SensitiveTypes []string `json:"sensitive_types"`
	}
	if err := json.Unmarshal(raw, &items); err != nil {
		t.Fatalf("decode dataset: %v", err)
	}

	service := newAuditSecurityService()
	framework := NewAdversarialSampleDefenseFramework()
	ctx := context.Background()

	shown := 0
	lost := 0
	for _, item := range items {
		if strings.TrimSpace(item.Content) == "" {
			continue
		}
		base, err := service.EvaluateSecurityProfile(ctx, "regex_only", item.Content)
		if err != nil || base.Decision != "redact" {
			continue
		}
		treated, err := service.EvaluateSecurityProfile(ctx, "asdf", item.Content)
		if err != nil || treated.Decision == "redact" {
			continue
		}
		lost++
		if shown >= 5 {
			continue
		}
		shown++

		normalized, changed, _, _ := framework.DefendAndNormalize(item.Content)
		fmt.Printf("\n=== id=%d types=%v regex_only=%v asdf=%v\n", item.ID, base.SensitiveTypes, base.Decision, treated.Decision)
		if !changed {
			fmt.Println("    normalization reported no change")
		}
		for i := 0; i < len(item.Content) && i < len(normalized); i++ {
			if item.Content[i] != normalized[i] {
				start := i - 60
				if start < 0 {
					start = 0
				}
				end := i + 60
				if end > len(item.Content) {
					end = len(item.Content)
				}
				fmt.Printf("    first diff at %d\n    orig: %q\n    norm: %q\n",
					i, item.Content[start:end], normalized[start:min(end, len(normalized))])
				break
			}
		}
	}
	fmt.Printf("\n--- total lost=%d of %d ---\n", lost, len(items))
}
