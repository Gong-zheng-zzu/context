// Command playground 是新功能的交互式体验台。
//
// 运行方式：
//
//	go run ./cmd/playground
//
// 设计意图：这些能力目前是**未接入生产链路的独立包**，在网页里体验不到。
// 本程序让你可以直接输入内容、立刻看到处理结果，用于亲手验证行为是否符合预期。
//
// 说明：只依赖各功能包本身，不依赖 internal/services
// （后者在本机 CGO 关闭时因既有 onnxruntime 依赖无法编译）。
package main

import (
	"bufio"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/memory/tiered"
	"github.com/contextkeeper/service/internal/multimodal/audio"
	"github.com/contextkeeper/service/internal/multimodal/vision"
	"github.com/contextkeeper/service/internal/security"
	"github.com/contextkeeper/service/internal/storage/asdffile"
)

// outputDir 结果输出目录，便于你打开查看。
const outputDir = "playground-output"

func main() {
	reader := bufio.NewReader(os.Stdin)

	fmt.Println("========================================")
	fmt.Println("  ContextKeeper 新功能体验台")
	fmt.Println("========================================")

	for {
		fmt.Println()
		fmt.Println("  1) 九层安全过滤   —— 输入文本，看逐层命中与脱敏结果")
		fmt.Println("  2) 图像敏感区脱敏 —— 生成示例图，检测并脱敏，输出 PNG 供对比")
		fmt.Println("  3) 声纹剥离       —— 合成两个说话人，看匿名化前后可链接性")
		fmt.Println("  4) 冷热分层归档   —— 输入记忆，看分层调度与 ASDF 落盘")
		fmt.Println("  0) 退出")
		fmt.Print("\n请选择: ")

		choice := strings.TrimSpace(readLine(reader))
		fmt.Println()

		switch choice {
		case "1":
			playFilter(reader)
		case "2":
			playVision()
		case "3":
			playAudio()
		case "4":
			playLifecycle(reader)
		case "0":
			fmt.Println("已退出。")
			return
		default:
			fmt.Printf("无法识别的选项 %q，请重新输入。\n", choice)
		}
	}
}

// ============================================================================
// 1) 九层安全过滤
// ============================================================================

func playFilter(reader *bufio.Reader) {
	fmt.Println("【九层安全过滤】")
	fmt.Println("可以试试输入包含这些内容的一句话（也可以直接回车用内置示例）：")
	fmt.Println("  手机号 / 身份证号 / 内网 IP / 系统路径 / JWT / 私钥")
	fmt.Print("\n请输入文本: ")

	text := strings.TrimSpace(readLine(reader))
	if text == "" {
		text = "联系张阿姨 13812345678，身份证 110101199003071234，" +
			"病历存放在 192.168.1.20，配置路径 /etc/passwd，令牌 eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc"
		fmt.Printf("（使用内置示例）\n原文: %s\n", text)
	}

	filter := security.NewNineLayerFilter()
	result := filter.Filter(text)

	fmt.Println("\n--- 逐层判定 ---")
	anyHit := false
	for _, layer := range result.Layers {
		if layer.Matches > 0 {
			anyHit = true
			fmt.Printf("  第 %v 层 %-12s 命中 %d 条\n", layer.LayerID, layer.Name, layer.Matches)
			for _, evidence := range layer.Evidence {
				fmt.Printf("      证据: %s\n", evidence)
			}
		}
	}
	if !anyHit {
		fmt.Println("  没有任何层命中（该文本被视为安全）")
	}

	fmt.Printf("\n总命中: %d    是否拦截: %v    耗时: %v\n",
		result.TotalMatches, result.Blocked, result.TotalElapsed)
	fmt.Printf("\n脱敏后: %s\n", result.Filtered)

	fmt.Println("\n提示：各层是在**原始文本上独立判决**的，因此逐层检出率才有统计意义；")
	fmt.Println("      命中内容是在收集全部结果后**统一脱敏**的，避免多次替换造成偏移错乱。")
}

// ============================================================================
// 2) 图像敏感区域脱敏
// ============================================================================

func playVision() {
	fmt.Println("【图像敏感区域检测与脱敏】")
	fmt.Println("正在生成示例图：左侧肤色块（模拟人脸）、右侧棋盘格（模拟二维码）...")

	img := makeDemoImage(320, 240)
	if err := ensureOutputDir(); err != nil {
		fmt.Printf("创建输出目录失败: %v\n", err)
		return
	}
	originalPath := filepath.Join(outputDir, "原始图.png")
	if err := savePNG(originalPath, img); err != nil {
		fmt.Printf("保存原图失败: %v\n", err)
		return
	}
	fmt.Printf("原图已保存: %s\n", originalPath)

	result, detect, err := vision.DeIdentifyImage(img, vision.DefaultPolicy())
	if err != nil {
		fmt.Printf("脱敏失败: %v\n", err)
		return
	}

	fmt.Printf("\n--- 检测结果（耗时 %v）---\n", detect.Elapsed)
	if len(detect.Regions) == 0 {
		fmt.Println("  未检测到敏感区域")
	} else {
		for i, region := range detect.Regions {
			fmt.Printf("  [%d] 类型=%-8s 位置=(%d,%d) 尺寸=%dx%d 置信度=%.2f\n",
				i+1, region.Kind, region.X, region.Y, region.W, region.H, region.Score)
			fmt.Printf("      判定方式: %s\n", region.Method)
			if region.Note != "" {
				fmt.Printf("      说明: %s\n", region.Note)
			}
		}
	}
	fmt.Printf("\n使用的方法: %v\n", detect.Methods)
	if detect.Degraded {
		fmt.Println("⚠ 本次检测发生了降级：")
		for _, note := range detect.Notes {
			fmt.Printf("    - %s\n", note)
		}
	}
	fmt.Printf("\n已应用的脱敏: %d 处\n", len(result.Applied))

	// 输出脱敏后的图，你可以打开与原图对比。
	deidentifiedPath := filepath.Join(outputDir, "脱敏后.png")
	if err := savePNG(deidentifiedPath, result.Image); err != nil {
		fmt.Printf("保存脱敏图失败: %v\n", err)
		return
	}
	fmt.Printf("脱敏图已保存: %s\n", deidentifiedPath)
	fmt.Println("\n请打开这两个文件对比查看。")
	fmt.Println("提示：结果中的 Method 字段如实标注了判定来源（模型 vs 启发式），不会混淆。")
}

// makeDemoImage 生成用于演示的图片：肤色块 + 棋盘格。
func makeDemoImage(w, h int) *image.RGBA {
	img := image.NewRGBA(image.Rect(0, 0, w, h))

	// 背景：中性灰。
	for y := 0; y < h; y++ {
		for x := 0; x < w; x++ {
			img.Set(x, y, color.RGBA{120, 120, 120, 255})
		}
	}
	// 肤色块：启发式人脸检测会命中。
	x0, y0 := w/8, h/4
	for y := y0; y < y0+h/3; y++ {
		for x := x0; x < x0+w/4; x++ {
			img.Set(x, y, color.RGBA{220, 170, 140, 255})
		}
	}
	// 高频黑白棋盘格：二维码启发式会命中。
	qx, qy := w/2, h/3
	for y := qy; y < qy+h/4; y++ {
		for x := qx; x < qx+w/4; x++ {
			if ((x-qx)/3+(y-qy)/3)%2 == 0 {
				img.Set(x, y, color.RGBA{0, 0, 0, 255})
			} else {
				img.Set(x, y, color.RGBA{255, 255, 255, 255})
			}
		}
	}
	return img
}

func savePNG(path string, img image.Image) error {
	file, err := os.Create(path)
	if err != nil {
		return err
	}
	defer file.Close()
	return png.Encode(file, img)
}

func ensureOutputDir() error {
	return os.MkdirAll(outputDir, 0o755)
}

// ============================================================================
// 3) 声纹剥离
// ============================================================================

func playAudio() {
	fmt.Println("【声纹剥离（去标识化）】")
	fmt.Println("正在合成两个不同说话人的元音片段...")

	const sampleRate = 16000
	// 两个说话人：基频与共振峰都不同，模拟男声与女声的差异。
	// 刻意把两个说话人的差异拉大（F0 相差 3 倍、共振峰也明显不同），
	// 否则合成元音彼此过于相似，"匿名化前"的可链接性本就很低，
	// 匿名化后的下降幅度会小到看不出效果。
	speakerA := audio.SynthesizeVowel(sampleRate, 700, 100, []float64{600, 1100, 2400})
	speakerB := audio.SynthesizeVowel(sampleRate, 700, 300, []float64{900, 2200, 3100})

	segments := []audio.SpeakerSegment{
		{SpeakerID: "说话人A", Label: "低沉嗓音 F0≈100Hz", PCM: speakerA, SampleRate: sampleRate},
		{SpeakerID: "说话人A", Label: "低沉嗓音（第二段）", PCM: speakerA, SampleRate: sampleRate},
		{SpeakerID: "说话人B", Label: "清亮嗓音 F0≈300Hz", PCM: speakerB, SampleRate: sampleRate},
		{SpeakerID: "说话人B", Label: "清亮嗓音（第二段）", PCM: speakerB, SampleRate: sampleRate},
	}

	before, after, err := audio.CompareAnonymization(segments, audio.DefaultAnonymizeConfig())
	if err != nil {
		fmt.Printf("匿名化失败: %v\n", err)
		return
	}

	fmt.Println("\n--- 可链接性（同一人 vs 不同人的相似度对比）---")
	fmt.Printf("  匿名化前：同人平均 %.4f   跨人平均 %.4f   对角优势 %.4f\n",
		before.SameSpeakerMean, before.CrossSpeakerMean, before.DiagonalDominance)
	fmt.Printf("  匿名化后：同人平均 %.4f   跨人平均 %.4f   对角优势 %.4f\n",
		after.SameSpeakerMean, after.CrossSpeakerMean, after.DiagonalDominance)

	reduction := audio.DominanceReduction(before, after)
	fmt.Printf("\n对角优势下降: %.2f%%\n", reduction*100)
	if reduction > 0 {
		fmt.Println("→ 可链接性下降，声纹线索被削弱。")
	} else {
		fmt.Println("→ 可链接性未下降，说明当前配置未能有效剥离身份特征。")
	}

	fmt.Println("\n关键说明：这里做的是**基频归一化**（把 F0 拉到统一目标值），")
	fmt.Println("而不是按比例搬移——比例搬移会完整保留说话人之间的相对差异")
	fmt.Println("（110Hz→121Hz、230Hz→253Hz 仍是 1:2），可链接性几乎不降。")
	fmt.Println("代价是听感会明显改变，这是「自然度换隐私」的取舍。")

	fmt.Println()
	fmt.Println("诚实提示：上面用的是**合成元音**，波形本身高度相似，因此基线的")
	fmt.Println("对角优势本就贴近 1.0，下降幅度看起来不明显。真实语音的说话人差异")
	fmt.Println("远大于此，同样配置下的可链接性下降会显著得多。若要用本模块的")
	fmt.Println("效果去支撑对外结论，请用真实语音语料做评测，不要用这里的数字。")
}

// ============================================================================
// 4) 冷热分层 + ASDF 归档
// ============================================================================

func playLifecycle(reader *bufio.Reader) {
	fmt.Println("【冷热分层生命周期 + ASDF 归档】")
	fmt.Print("请输入一条记忆内容（直接回车用内置示例）: ")

	content := strings.TrimSpace(readLine(reader))
	if content == "" {
		content = "李奶奶今天上午在公园散步，遇到老同事王阿姨。"
		fmt.Printf("（使用内置示例）\n")
	}

	dir, err := os.MkdirTemp("", "playground-archive")
	if err != nil {
		fmt.Printf("创建临时目录失败: %v\n", err)
		return
	}
	defer os.RemoveAll(dir)

	archiver, err := asdffile.NewArchiveStore(filepath.Join(dir, "cold-archive"))
	if err != nil {
		fmt.Printf("创建归档存储失败: %v\n", err)
		return
	}

	// 时限压到亚秒级，让分层过程立刻可见。
	policy := tiered.TierPolicy{
		HotMaxAge:                400 * time.Millisecond,
		WarmMaxAge:               400 * time.Millisecond,
		ColdMaxAge:               time.Hour,
		FrozenMaxAge:             time.Hour,
		HotBudgetBytes:           1 << 20,
		WarmBudgetBytes:          1 << 20,
		MinAccessCountToKeepWarm: 100,
	}

	provider := &contentProvider{content: map[string][]byte{"mem-1": []byte(content)}}
	manager := tiered.NewManager(policy, archiver, provider)

	item := &tiered.MemoryItem{
		ID:             "mem-1",
		SizeBytes:      int64(len(content)),
		CreatedAt:      time.Now(),
		LastAccessedAt: time.Now(),
		AccessCount:    1,
	}
	if err := manager.Add(item); err != nil {
		fmt.Printf("登记失败: %v\n", err)
		return
	}
	fmt.Printf("\n已登记，当前阶段: %s\n", item.Tier)

	// Classify 逐级降级：一次调度只降一层，因此需要连续两轮才到冷层。
	fmt.Println("\n--- 第 1 轮调度（热 → 温）---")
	time.Sleep(500 * time.Millisecond)
	runCycle(manager)

	fmt.Println("\n--- 第 2 轮调度（温 → 冷，触发归档）---")
	time.Sleep(500 * time.Millisecond)
	runCycle(manager)

	current, _ := manager.Item("mem-1")
	fmt.Printf("\n当前阶段: %s\n", current.Tier)

	if current.Tier == tiered.TierCold {
		fmt.Println("\n--- 归档文件 ---")
		entries, err := os.ReadDir(filepath.Join(dir, "cold-archive"))
		if err == nil {
			for _, entry := range entries {
				info, _ := entry.Info()
				fmt.Printf("  %s  %d 字节\n", entry.Name(), info.Size())
			}
		}
		restored, err := archiver.Restore("mem-1")
		if err != nil {
			fmt.Printf("读回失败: %v\n", err)
			return
		}
		fmt.Printf("\n从归档读回: %q\n", restored)
		fmt.Printf("与原始一致: %v\n", string(restored) == content)
	}
}

// contentProvider 提供记忆内容用于归档。
type contentProvider struct {
	content map[string][]byte
}

func (p *contentProvider) Payload(id string) ([]byte, error) {
	data, ok := p.content[id]
	if !ok {
		return nil, fmt.Errorf("未知条目 %q", id)
	}
	return data, nil
}

// runCycle 执行一轮调度并打印迁移。
func runCycle(manager *tiered.Manager) {
	results := manager.Apply(manager.Evaluate())
	if len(results) == 0 {
		fmt.Println("  无迁移")
		return
	}
	for _, result := range results {
		if result.Applied {
			fmt.Printf("  %s → %s  （%s）\n",
				result.Transition.From, result.Transition.To, result.Transition.Reason)
		} else {
			fmt.Printf("  失败: %s\n", result.Error)
		}
	}
}

// readLine 读取一行输入。
func readLine(reader *bufio.Reader) string {
	line, err := reader.ReadString('\n')
	if err != nil && line == "" {
		return ""
	}
	line = strings.TrimRight(line, "\r\n")
	// 去掉 UTF-8 BOM 与零宽字符。
	//
	// 从某些终端、编辑器或管道粘贴时，行首会带上这些不可见字符，
	// 于是输入"看起来完全正确"却匹配不上任何选项——这类问题极难自查。
	line = strings.TrimFunc(line, func(r rune) bool {
		return r == '\ufeff' || r == '\u200b' || r == '\u200c' || r == '\u200d'
	})
	return strings.TrimSpace(line)
}
