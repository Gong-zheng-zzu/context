// Command tiered-demo 演示冷热五阶段生命周期 + ASDF 冷数据归档的端到端效果。
//
// 运行方式：
//
//	go run ./cmd/tiered-demo
//
// 说明：本 demo 只依赖 internal/memory/tiered 与 internal/storage/asdffile，
// 不依赖 internal/services——后者在本机（CGO 关闭）因既有 onnxruntime 依赖
// 无法编译。生产装配请见 internal/services/tiered_lifecycle_service.go。
package main

import (
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/contextkeeper/service/internal/memory/tiered"
	"github.com/contextkeeper/service/internal/storage/asdffile"
)

// demoProvider 提供记忆内容，用于冷层归档。
type demoProvider struct {
	content map[string][]byte
}

func (p *demoProvider) Payload(id string) ([]byte, error) {
	data, ok := p.content[id]
	if !ok {
		return nil, fmt.Errorf("未知条目 %q", id)
	}
	return data, nil
}

func main() {
	dir, err := os.MkdirTemp("", "tiered-demo")
	if err != nil {
		fmt.Printf("创建临时目录失败: %v\n", err)
		os.Exit(1)
	}
	defer os.RemoveAll(dir)

	archiveDir := filepath.Join(dir, "cold-archive")
	archiver, err := asdffile.NewArchiveStore(archiveDir)
	if err != nil {
		fmt.Printf("创建归档存储失败: %v\n", err)
		os.Exit(1)
	}

	// 把各层时限压到亚秒级，让分层过程在演示中肉眼可见。
	policy := tiered.TierPolicy{
		HotMaxAge:                400 * time.Millisecond,
		WarmMaxAge:               400 * time.Millisecond,
		ColdMaxAge:               time.Hour,
		FrozenMaxAge:             time.Hour,
		HotBudgetBytes:           1 << 20,
		WarmBudgetBytes:          1 << 20,
		MinAccessCountToKeepWarm: 100, // 设很大 → 不保级，必定降冷
	}

	provider := &demoProvider{content: map[string][]byte{}}
	manager := tiered.NewManager(policy, archiver, provider)

	fmt.Println("=== 1. 登记 5 条记忆（初始都在热层）===")
	for i := 1; i <= 5; i++ {
		id := fmt.Sprintf("mem-%d", i)
		provider.content[id] = []byte(fmt.Sprintf("第 %d 条记忆的原始内容", i))
		if err := manager.Add(&tiered.MemoryItem{
			ID:             id,
			SizeBytes:      1024,
			CreatedAt:      time.Now(),
			LastAccessedAt: time.Now(),
			AccessCount:    1,
		}); err != nil {
			fmt.Printf("登记 %s 失败: %v\n", id, err)
			os.Exit(1)
		}
	}
	showTiers(manager, 1, 5)

	// Classify 逐级降级：一次调度只降一层。
	fmt.Println("\n=== 2. 闲置后第 1 轮调度：热 → 温 ===")
	time.Sleep(500 * time.Millisecond)
	runCycle(manager, "第1轮")
	showTiers(manager, 1, 5)

	fmt.Println("\n=== 3. 继续闲置，第 2 轮调度：温 → 冷（触发 ASDF 归档）===")
	time.Sleep(500 * time.Millisecond)
	runCycle(manager, "第2轮")
	showTiers(manager, 1, 5)

	fmt.Println("\n=== 4. 归档文件（ASDF + LZ4）===")
	showArchiveFiles(archiveDir)

	fmt.Println("\n=== 5. 从归档读回 mem-3，验证内容无损 ===")
	restored, err := archiver.Restore("mem-3")
	if err != nil {
		fmt.Printf("读回失败: %v\n", err)
		os.Exit(1)
	}
	fmt.Printf("归档内容: %q\n", restored)
	fmt.Printf("与原始一致: %v\n", string(restored) == string(provider.content["mem-3"]))

	fmt.Println("\n=== 6. 机器遗忘：标记 mem-2，下一轮进入遗忘态并删除归档 ===")
	if err := manager.SetForgetRequested("mem-2", true); err != nil {
		fmt.Printf("设置遗忘失败: %v\n", err)
		os.Exit(1)
	}
	time.Sleep(100 * time.Millisecond)
	runCycle(manager, "遗忘轮")
	showTiers(manager, 1, 5)
	if _, err := archiver.Restore("mem-2"); err != nil {
		fmt.Printf("mem-2 归档已不可读（符合预期）: %v\n", err)
	} else {
		fmt.Println("警告：mem-2 归档仍可读，与机器遗忘预期不符")
	}
	showArchiveFiles(archiveDir)

	fmt.Println("\n演示结束。")
}

// runCycle 执行一轮调度并打印迁移明细。
func runCycle(manager *tiered.Manager, label string) {
	report := manager.Evaluate()
	results := manager.Apply(report)
	if len(results) == 0 {
		fmt.Printf("%s: 无迁移\n", label)
		return
	}
	for _, result := range results {
		if result.Applied {
			fmt.Printf("%s: %s  %s → %s  （%s）\n",
				label, result.Transition.ItemID,
				result.Transition.From, result.Transition.To, result.Transition.Reason)
		} else {
			fmt.Printf("%s: %s  失败：%s\n", label, result.Transition.ItemID, result.Error)
		}
	}
}

// showTiers 打印指定条目的当前阶段。
func showTiers(manager *tiered.Manager, from, to int) {
	for i := from; i <= to; i++ {
		id := fmt.Sprintf("mem-%d", i)
		item, ok := manager.Item(id)
		if !ok {
			continue
		}
		fmt.Printf("  %s: %s\n", id, item.Tier)
	}
}

// showArchiveFiles 列出归档目录中的文件及其大小。
func showArchiveFiles(dir string) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		fmt.Printf("读取归档目录失败: %v\n", err)
		return
	}
	if len(entries) == 0 {
		fmt.Println("  （空）")
		return
	}
	for _, entry := range entries {
		info, err := entry.Info()
		if err != nil {
			continue
		}
		fmt.Printf("  %s  %d 字节\n", entry.Name(), info.Size())
	}
}
