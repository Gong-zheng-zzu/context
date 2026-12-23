package security

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"testing"
)

// TestCASIAItemLevelContribution 统计 CASIA 在给定语料上的条目级作用：
// 过滤了多少条正则命中、其中多少条属于"同文档仍有其它命中"、真实翻转文档多少篇。
// 默认跳过，设置 CASIA_DIAG_DATASET 后执行。
func TestCASIAItemLevelContribution(t *testing.T) {
	dataset := os.Getenv("CASIA_DIAG_DATASET")
	if dataset == "" {
		t.Skip("set CASIA_DIAG_DATASET to run the diagnostic")
	}

	raw, err := os.ReadFile(dataset)
	if err != nil {
		t.Fatalf("read dataset: %v", err)
	}
	var items []struct {
		ID      int    `json:"id"`
		Content string `json:"content"`
	}
	if err := json.Unmarshal(raw, &items); err != nil {
		t.Fatalf("decode dataset: %v", err)
	}

	service := newAuditSecurityService()
	if service.multiLayerDetector == nil || service.multiLayerDetector.casiaAlgorithm == nil {
		t.Fatal("casia pipeline unavailable")
	}
	ctx := context.Background()
	_ = ctx

	var (
		docs          int
		itemTotal     int
		itemDropped   int
		docFlipped    int
		docMultiDrop  int
		negativeDrops int
	)

	for _, item := range items {
		if len(item.Content) == 0 {
			continue
		}
		docs++
		detected := service.detector.Detect(item.Content)
		itemTotal += len(detected)
		if len(detected) == 0 {
			continue
		}

		// 逐条复算 CASIA 判定，记录被丢弃条目的上下文权重方向。
		keptCount := 0
		droppedHere := 0
		for _, candidate := range detected {
			evidence := service.multiLayerDetector.casiaAlgorithm.AnalyzeContext(
				item.Content, candidate.Start, candidate.End, string(candidate.Type),
				service.multiLayerDetector.casiaAlgorithm.config.ContextWindow,
			)
			adjusted := candidate.Confidence * evidence.NormalizedWeight
			if evidence.RawWeight >= 0 {
				if floor := candidate.Confidence * casiaConfidenceFloor(service.multiLayerDetector.casiaAlgorithm.config); adjusted < floor {
					adjusted = floor
				}
			}
			if adjusted > 0.3 {
				keptCount++
			} else {
				droppedHere++
				if evidence.RawWeight < 0 {
					negativeDrops++
				}
			}
		}

		itemDropped += droppedHere
		if droppedHere > 0 && keptCount > 0 {
			docMultiDrop++
		}
		if keptCount == 0 {
			docFlipped++
		}
	}

	fmt.Printf("\n=== %s\n", dataset)
	fmt.Printf("docs=%d items=%d dropped=%d (%.4f) negative_drops=%d\n",
		docs, itemTotal, itemDropped, float64(itemDropped)/float64(max(1, itemTotal)), negativeDrops)
	fmt.Printf("docs_with_partial_drop=%d  docs_flipped_to_allow=%d (%.4f)\n",
		docMultiDrop, docFlipped, float64(docFlipped)/float64(max(1, docs)))
}
