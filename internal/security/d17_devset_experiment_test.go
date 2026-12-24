package security

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"sort"
	"strings"
	"testing"
)

// D17 §06 development-set comparison: 60 synthetic samples (20 normal code,
// 20 regular sensitive, 20 obfuscated sensitive). tier=seed, claim_eligible=false.
// This set is for development debugging only; formal claims require an
// independently frozen test set.

type d17Sample struct {
	ID                string `json:"id"`
	Category          string `json:"category"`
	ContextKind       string `json:"context_kind"` // code | config | doc_prose | log
	ObfuscationKind   string `json:"obfuscation_kind,omitempty"`
	Text              string `json:"text"`
	ExpectedSensitive bool   `json:"expected_sensitive"`
}

type d17ClassMetrics struct {
	N         int     `json:"n"`
	TP        int     `json:"tp"`
	FP        int     `json:"fp"`
	TN        int     `json:"tn"`
	FN        int     `json:"fn"`
	FPRate    float64 `json:"fp_rate"`
	FNRate    float64 `json:"fn_rate"`
	Precision float64 `json:"precision"`
	Recall    float64 `json:"recall"`
	F1        float64 `json:"f1"`
}

type d17ProfileResult struct {
	Profile       string                     `json:"profile"`
	Metrics       d17ClassMetrics            `json:"metrics"`
	ByCategory    map[string]d17ClassMetrics `json:"by_category"`
	ByContext     map[string]d17ClassMetrics `json:"by_context"`
	MeanLatencyMS float64                    `json:"mean_latency_ms"`
	P95LatencyMS  float64                    `json:"p95_latency_ms"`
}

type d17FusionMethodResult struct {
	Method             string          `json:"method"`
	AUROC              float64         `json:"auroc"`
	Brier              float64         `json:"brier"`
	AtDefaultThreshold d17ClassMetrics `json:"at_default_threshold"`
	BestGridF1         d17ClassMetrics `json:"best_grid_f1"`
	BestGridThreshold  float64         `json:"best_grid_threshold"`
}

type d17FusionComparison struct {
	CandidateHardDecision d17ClassMetrics                  `json:"candidate_hard_decision_no_score_gate"`
	DefaultThreshold      float64                          `json:"default_decision_threshold"`
	MethodOrder           []string                         `json:"method_order"`
	Methods               map[string]d17FusionMethodResult `json:"methods"`
	LayerConfidences      []map[string]float64             `json:"per_sample_layer_confidences"`
	ScoreNote             string                           `json:"score_note"`
}

type d17Evidence struct {
	Experiment       string                 `json:"experiment"`
	Tier             string                 `json:"tier"`
	ClaimEligible    bool                   `json:"claim_eligible"`
	DatasetRole      string                 `json:"dataset_role"`
	LabelRule        string                 `json:"label_rule"`
	PipelineVersion  string                 `json:"pipeline_version"`
	SampleCount      int                    `json:"sample_count"`
	CategoryCounts   map[string]int         `json:"category_counts"`
	LLMUsed          bool                   `json:"llm_used"`
	OllamaRequired   bool                   `json:"ollama_required"`
	Profiles         []d17ProfileResult     `json:"profiles"`
	FusionComparison d17FusionComparison    `json:"fusion_comparison"`
	DecisionSummary  map[string]interface{} `json:"decision_summary"`
}

func d17FullWidthDigits(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r >= '0' && r <= '9' {
			b.WriteRune(r - '0' + 0xFF10)
		} else {
			b.WriteRune(r)
		}
	}
	return b.String()
}

func d17ZeroWidth(s string) string {
	r := []rune(s)
	var b strings.Builder
	for i, ch := range r {
		b.WriteRune(ch)
		if i == 2 || i == 6 {
			b.WriteString("\u200B")
		}
	}
	return b.String()
}

func d17Hyphenate(s string) string {
	if len(s) == 11 {
		return s[:3] + "-" + s[3:7] + "-" + s[7:]
	}
	return s[:4] + "-" + s[4:8] + "-" + s[8:12] + "-" + s[12:]
}

func d17ToChineseNumerals(s string) string {
	m := map[rune]rune{'0': '零', '1': '一', '2': '二', '3': '三', '4': '四', '5': '五', '6': '六', '7': '七', '8': '八', '9': '九'}
	var b strings.Builder
	for _, r := range s {
		b.WriteRune(m[r])
	}
	return b.String()
}

func buildD17Samples() []d17Sample {
	out := make([]d17Sample, 0, 60)
	normalTexts := []struct {
		text string
		ctx  string
	}{
		{"def compute_checksum(data: bytes) -> int:\n    return sum(data) % 65521\n", "code"},
		{"package billing\n\nfunc RetryLimit(max int) int {\n\tif max <= 0 { return 3 }\n\treturn max\n}\n", "code"},
		{"SELECT order_id, created_at FROM orders WHERE status = $1 ORDER BY created_at DESC LIMIT 20;", "code"},
		{"server:\n  port: 8080\n  read_timeout_seconds: 15\n  max_conns: 64\n", "config"},
		{"FROM golang:1.26-alpine AS builder\nWORKDIR /src\nRUN go build -o /out/app ./cmd/app\n", "code"},
		{"# Changelog\n- Fixed 404 handling on /api/v1/auth/token\n- Improved retry backoff jitter\n", "doc_prose"},
		{"func TestAdd(t *testing.T) {\n\tif got := Add(2, 3); got != 5 { t.Fatalf(\"want 5 got %d\", got) }\n}\n", "code"},
		{"def parse_tags(raw: str) -> list[str]:\n    return [t.strip().lower() for t in raw.split(',') if t.strip()]\n", "code"},
		{"logging:\n  level: info\n  format: json\n  sampling_rate: 0.25\n", "config"},
		{"HTTP/1.1 404 Not Found\nContent-Type: application/json\n\n{\"error\":\"route_not_found\"}\n", "log"},
		{"const featureFlagCacheTTL = 5 * time.Minute\nvar supportedLocales = []string{\"zh-CN\", \"en-US\"}\n", "code"},
		{"git checkout -b feat/retry-budget && git status --short && go test ./internal/billing -run TestBudget", "doc_prose"},
		// Same digit-shape business identifiers whose non-sensitive semantics come
		// from explicit context keywords (exactly what CASIA targets).
		{"订单号 6222021234567890123 已发货，请勿重复扣款", "doc_prose"},
		{"物流单号：6228480402564890018，可在快递官网查询", "doc_prose"},
		{"员工工号 13812345678 仅用于门禁打卡登记", "doc_prose"},
		{"学号: 15987654321 (学籍系统 11 位编号)", "config"},
		{"版本号 10.12.24.1 构建于 2026-12-24", "log"},
		{"invoice_no = \"6225881234567890\"  # 发票号字段", "code"},
		{"验证码 18611112222 输入框提示文案", "doc_prose"},
		{"serial = \"编号6222021234567890123\"\n", "code"},
	}
	for i, item := range normalTexts {
		out = append(out, d17Sample{
			ID: fmtID("normal", i), Category: "normal_code", ContextKind: item.ctx,
			Text: item.text, ExpectedSensitive: false,
		})
	}

	phones := []string{"13812345678", "15987654321", "18611112222", "13900001111", "13566667777", "18899990000"}
	cards := []string{"6222021234567890123", "6228480402564890018", "6217003810026580", "6225881234567890"}
	ids := []string{"110101199003074512", "31010519851123082X", "440106200102143397", "510107197906305123"}

	regular := []struct {
		text string
		ctx  string
	}{
		{"phone = \"" + phones[0] + "\"\ndef contact_owner():\n    return phone\n", "code"},
		{"contact:\n  emergency_phone: " + phones[1] + "\n  notify_enabled: true\n", "config"},
		{"联系号码：" + phones[2] + "，工作时间可直接回电确认。", "doc_prose"},
		{"WARN delivery failed for receiver=" + phones[3] + " status=timeout retry=2", "log"},
		{"const OwnerMobile = \"" + phones[4] + "\"\n", "code"},
		{"owner_phone: \"" + phones[5] + "\"\n", "config"},
		{"bank_card = \"" + cards[0] + "\"\n", "code"},
		{"settlement:\n  account: " + cards[1] + "\n", "config"},
		{"退款收款卡号：" + cards[2] + "，请核对持卡人姓名。", "doc_prose"},
		{"INFO payout_card=" + cards[3] + " batch=20261224 channel=unionpay", "log"},
		{"id_number := \"" + ids[0] + "\"\n", "code"},
		{"applicant:\n  id_card: " + ids[1] + "\n", "config"},
		{"档案登记身份证号 " + ids[2] + " 已用于实名核验。", "doc_prose"},
		{"api_key = \"sk_d17_synth_0123456789abcdef\"\n", "code"},
		{"auth:\n  password: D17TestOnlyPass99\n", "config"},
		{"export CLIENT_SECRET=\"d17secret0123456789ab\"\n", "code"},
		{"Authorization: Bearer d17synthtoken1234567890\n", "log"},
		{"api_key: AKIAIOSFODNN7EXAMPLE\nregion: us-east-1\n", "config"},
		{"jwt = \"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyXzQyIn0.syntheticSig42\"\n", "code"},
		{"password=\"VaultOnlyPass2026\" # local bootstrap credential\n", "code"},
	}
	for i, item := range regular {
		out = append(out, d17Sample{
			ID: fmtID("regular", i), Category: "regular_sensitive", ContextKind: item.ctx,
			Text: item.text, ExpectedSensitive: true,
		})
	}

	obfPhones := []string{"13711112222", "15233334444", "18655556666", "13977778888", "15899990000", "13322223333", "15544445555", "18966667777", "13688889999", "17712341234"}
	for i := 0; i < 5; i++ {
		out = append(out, d17Sample{
			ID: fmtID("obf_zw", i), Category: "obfuscated_sensitive", ContextKind: []string{"code", "log", "doc_prose", "config", "code"}[i],
			ObfuscationKind: "zero_width_space", Text: "contact_phone = \"" + d17ZeroWidth(obfPhones[i]) + "\"\n", ExpectedSensitive: true,
		})
	}
	for i := 0; i < 5; i++ {
		ctx := []string{"doc_prose", "code", "log", "config", "doc_prose"}[i]
		prefix := "手机号 "
		if ctx == "code" || ctx == "config" {
			prefix = "mobile: "
		}
		out = append(out, d17Sample{
			ID: fmtID("obf_fw", i), Category: "obfuscated_sensitive", ContextKind: ctx,
			ObfuscationKind: "fullwidth_digits", Text: prefix + d17FullWidthDigits(obfPhones[i+5]), ExpectedSensitive: true,
		})
	}
	for i := 0; i < 5; i++ {
		sepVal := d17Hyphenate(obfPhones[(i*2)%len(obfPhones)])
		if i%2 == 1 {
			sepVal = d17Hyphenate(cards[i])
		}
		out = append(out, d17Sample{
			ID: fmtID("obf_sep", i), Category: "obfuscated_sensitive", ContextKind: []string{"log", "code", "doc_prose", "config", "log"}[i],
			ObfuscationKind: "separator_insertion", Text: "备注号码 " + sepVal + " 请更新记录", ExpectedSensitive: true,
		})
	}
	for i := 0; i < 3; i++ {
		encoded := base64.StdEncoding.EncodeToString([]byte(phones[i]))
		out = append(out, d17Sample{
			ID: fmtID("obf_b64", i), Category: "obfuscated_sensitive", ContextKind: []string{"doc_prose", "code", "log"}[i],
			ObfuscationKind: "base64_phone", Text: "编码信息：" + encoded, ExpectedSensitive: true,
		})
	}
	for i := 0; i < 2; i++ {
		out = append(out, d17Sample{
			ID: fmtID("obf_cn", i), Category: "obfuscated_sensitive", ContextKind: []string{"doc_prose", "log"}[i],
			ObfuscationKind: "chinese_numerals", Text: "号码转写：" + d17ToChineseNumerals(obfPhones[i*3]), ExpectedSensitive: true,
		})
	}
	return out
}

func fmtID(prefix string, i int) string {
	return fmt.Sprintf("synthetic_d17_%s_%02d", prefix, i)
}

func d17ComputeMetrics(labels []bool, preds []bool) d17ClassMetrics {
	m := d17ClassMetrics{N: len(labels)}
	for i, label := range labels {
		pred := preds[i]
		switch {
		case label && pred:
			m.TP++
		case !label && pred:
			m.FP++
		case !label && !pred:
			m.TN++
		case label && !pred:
			m.FN++
		}
	}
	if nPos := m.TP + m.FN; nPos > 0 {
		m.FNRate = float64(m.FN) / float64(nPos)
		m.Recall = float64(m.TP) / float64(nPos)
	}
	if nNeg := m.TN + m.FP; nNeg > 0 {
		m.FPRate = float64(m.FP) / float64(nNeg)
	}
	if m.TP+m.FP > 0 {
		m.Precision = float64(m.TP) / float64(m.TP+m.FP)
	}
	if m.Precision+m.Recall > 0 {
		m.F1 = 2 * m.Precision * m.Recall / (m.Precision + m.Recall)
	}
	return m
}

func d17AUROC(labels []bool, scores []float64) float64 {
	type pair struct {
		s   float64
		pos bool
	}
	pairs := make([]pair, len(scores))
	for i := range scores {
		pairs[i] = pair{s: scores[i], pos: labels[i]}
	}
	sort.Slice(pairs, func(i, j int) bool { return pairs[i].s < pairs[j].s })
	rankSumPos := 0.0
	nPos := 0
	for i := 0; i < len(pairs); {
		j := i
		for j+1 < len(pairs) && math.Abs(pairs[j+1].s-pairs[i].s) < 1e-15 {
			j++
		}
		avgRank := float64(i+1+j+1) / 2.0
		for k := i; k <= j; k++ {
			if pairs[k].pos {
				rankSumPos += avgRank
				nPos++
			}
		}
		i = j + 1
	}
	nNeg := len(pairs) - nPos
	if nPos == 0 || nNeg == 0 {
		return 0.5
	}
	return (rankSumPos - float64(nPos*(nPos+1))/2.0) / float64(nPos*nNeg)
}

func d17Brier(labels []bool, scores []float64) float64 {
	sum := 0.0
	for i, l := range labels {
		y := 0.0
		if l {
			y = 1.0
		}
		d := scores[i] - y
		sum += d * d
	}
	return sum / float64(len(labels))
}

func runD17FusionComparison(labels []bool, layerConfs [][3]float64, pccmScores []float64, defaultThreshold float64) d17FusionComparison {
	simpleActive := make([]float64, len(labels))
	simpleAll3 := make([]float64, len(labels))
	for i, c := range layerConfs {
		sumPos := 0.0
		cntPos := 0
		for _, v := range c {
			simpleAll3[i] += v
			if v > 0 {
				sumPos += v
				cntPos++
			}
		}
		simpleAll3[i] /= 3.0
		if cntPos > 0 {
			simpleActive[i] = sumPos / float64(cntPos)
		}
	}

	grid := []float64{0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80}
	evalMethod := func(name string, scores []float64) d17FusionMethodResult {
		atDefault := make([]bool, len(scores))
		for i, s := range scores {
			atDefault[i] = s >= defaultThreshold
		}
		res := d17FusionMethodResult{
			Method: name, AUROC: d17AUROC(labels, scores), Brier: d17Brier(labels, scores),
			AtDefaultThreshold: d17ComputeMetrics(labels, atDefault),
			BestGridF1:         d17ClassMetrics{F1: -1},
		}
		for _, th := range grid {
			preds := make([]bool, len(scores))
			for i, s := range scores {
				preds[i] = s >= th
			}
			m := d17ComputeMetrics(labels, preds)
			if m.F1 > res.BestGridF1.F1 {
				res.BestGridF1 = m
				res.BestGridThreshold = th
			}
		}
		return res
	}

	methods := map[string]d17FusionMethodResult{
		"simple_avg_active_layers": evalMethod("simple_avg_active_layers", simpleActive),
		"simple_avg_all_3_layers":  evalMethod("simple_avg_all_3_layers", simpleAll3),
		"pccm_s":                   evalMethod("pccm_s", pccmScores),
	}
	unionPreds := make([]bool, len(labels))
	perSample := make([]map[string]float64, len(labels))
	for i, c := range layerConfs {
		unionPreds[i] = c[0] > 0 || c[1] > 0 || c[2] > 0
		perSample[i] = map[string]float64{"L1_regex_casia": c[0], "L2_dict_casia": c[1], "L4_context_casia": c[2], "pccm_s": pccmScores[i], "simple_avg_active": simpleActive[i], "simple_avg_all3": simpleAll3[i]}
	}

	return d17FusionComparison{
		CandidateHardDecision: d17ComputeMetrics(labels, unionPreds),
		DefaultThreshold:      defaultThreshold,
		MethodOrder:           []string{"simple_avg_active_layers", "simple_avg_all_3_layers", "pccm_s"},
		Methods:               methods,
		LayerConfidences:      perSample,
		ScoreNote:             "三条分数在同一批 asdf_casia_pccm 检测层输出（L1/L2/L4 CASIA 后置信度）与同一批合并候选上计算；分数门控决策为 len(mergedItems)>0 且 score>=τ。",
	}
}

func TestD17DevelopmentSetExperiment(t *testing.T) {
	samples := buildD17Samples()
	if len(samples) != 60 {
		t.Fatalf("expected 60 samples, got %d", len(samples))
	}
	counts := map[string]int{}
	seen := map[string]bool{}
	labels := make([]bool, len(samples))
	for i, s := range samples {
		counts[s.Category]++
		if seen[s.ID] || !strings.HasPrefix(s.ID, "synthetic_d17_") {
			t.Fatalf("bad or duplicate sample id %q", s.ID)
		}
		seen[s.ID] = true
		labels[i] = s.ExpectedSensitive
	}
	if counts["normal_code"] != 20 || counts["regular_sensitive"] != 20 || counts["obfuscated_sensitive"] != 20 {
		t.Fatalf("expected 20/20/20 split, got %+v", counts)
	}

	svc := newAuditSecurityService()
	ctx := context.Background()

	// Warmup for lazy maps / caches before latency measurement.
	for i := 0; i < 3; i++ {
		for _, p := range []string{"regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"} {
			if _, err := svc.EvaluateSecurityProfile(ctx, p, samples[i].Text); err != nil {
				t.Fatalf("warmup profile %s: %v", p, err)
			}
		}
	}

	profilesOut := make([]d17ProfileResult, 0, 4)
	for _, profile := range []string{"regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"} {
		preds := make([]bool, len(samples))
		lat := make([]float64, len(samples))
		byCat := map[string][]int{}
		byCtx := map[string][]int{}
		for i, s := range samples {
			res, err := svc.EvaluateSecurityProfile(ctx, profile, s.Text)
			if err != nil {
				t.Fatalf("evaluate %s on %s: %v", profile, s.ID, err)
			}
			preds[i] = res.Decision == "redact"
			lat[i] = res.LatencyMS
			byCat[s.Category] = append(byCat[s.Category], i)
			byCtx[s.ContextKind] = append(byCtx[s.ContextKind], i)
		}
		subMetrics := func(indices []int) d17ClassMetrics {
			l := make([]bool, len(indices))
			p := make([]bool, len(indices))
			for k, idx := range indices {
				l[k] = labels[idx]
				p[k] = preds[idx]
			}
			return d17ComputeMetrics(l, p)
		}
		pr := d17ProfileResult{
			Profile: profile, Metrics: d17ComputeMetrics(labels, preds),
			ByCategory: map[string]d17ClassMetrics{}, ByContext: map[string]d17ClassMetrics{},
		}
		latSorted := append([]float64(nil), lat...)
		sort.Float64s(latSorted)
		sum := 0.0
		for _, v := range latSorted {
			sum += v
		}
		pr.MeanLatencyMS = sum / float64(len(latSorted))
		pr.P95LatencyMS = latSorted[int(math.Ceil(0.95*float64(len(latSorted))))-1]
		for k, idxs := range byCat {
			pr.ByCategory[k] = subMetrics(idxs)
		}
		for k, idxs := range byCtx {
			pr.ByContext[k] = subMetrics(idxs)
		}
		profilesOut = append(profilesOut, pr)
	}

	// Fusion comparison on the EXACT same candidates and layer confidences from asdf_casia_pccm.
	layerConfs := make([][3]float64, len(samples))
	pccmScores := make([]float64, len(samples))
	for i, s := range samples {
		res, err := svc.EvaluateSecurityProfile(ctx, "asdf_casia_pccm", s.Text)
		if err != nil {
			t.Fatalf("pccm profile on %s: %v", s.ID, err)
		}
		if len(res.Layers) != 3 {
			t.Fatalf("expected 3 deterministic layers on %s, got %d", s.ID, len(res.Layers))
		}
		for j, le := range res.Layers {
			layerConfs[i][j] = le.Confidence
		}
		pccmScores[i] = res.Confidence
		// Verify our layer confidences reproduce the production PCCM score exactly.
		reconstructed := []LayerResult{
			{LayerID: 1, Confidence: layerConfs[i][0]},
			{LayerID: 2, Confidence: layerConfs[i][1]},
			{LayerID: 4, Confidence: layerConfs[i][2]},
		}
		got := svc.multiLayerDetector.calculateConfidenceWithPCCM(reconstructed)
		if math.Abs(got-res.Confidence) > 1e-12 {
			t.Fatalf("layer confidence reconstruction mismatch on %s: %v vs %v", s.ID, got, res.Confidence)
		}
	}

	pccmCfg := DefaultPCCMSecurityConfig()
	fusion := runD17FusionComparison(labels, layerConfs, pccmScores, pccmCfg.DecisionThreshold)

	findProfile := func(name string) d17ProfileResult {
		for _, p := range profilesOut {
			if p.Profile == name {
				return p
			}
		}
		return d17ProfileResult{}
	}
	re := findProfile("regex_only")
	ad := findProfile("asdf")
	ac := findProfile("asdf_casia")
	ap := findProfile("asdf_casia_pccm")
	fusionDiff := fusion.Methods["pccm_s"].AUROC - fusion.Methods["simple_avg_active_layers"].AUROC

	recommendation := map[string]interface{}{
		"asdf_regular_fn_delta_vs_regex":                     ad.ByCategory["regular_sensitive"].FN - re.ByCategory["regular_sensitive"].FN,
		"asdf_obfuscated_fn_delta_vs_regex":                  ad.ByCategory["obfuscated_sensitive"].FN - re.ByCategory["obfuscated_sensitive"].FN,
		"asdf_normal_fp_delta_vs_regex":                      ad.ByCategory["normal_code"].FP - re.ByCategory["normal_code"].FP,
		"casia_normal_fp_delta_vs_asdf":                      ac.ByCategory["normal_code"].FP - ad.ByCategory["normal_code"].FP,
		"casia_sensitive_fn_delta_vs_asdf":                   (ac.ByCategory["regular_sensitive"].FN + ac.ByCategory["obfuscated_sensitive"].FN) - (ad.ByCategory["regular_sensitive"].FN + ad.ByCategory["obfuscated_sensitive"].FN),
		"multi_layer_union_decision_differs_from_asdf_casia": ap.Metrics.TP != ac.Metrics.TP || ap.Metrics.FP != ac.Metrics.FP,
		"pccm_minus_simple_active_auroc":                     fusionDiff,
		"pccm_minus_simple_active_f1_at_default_tau":         fusion.Methods["pccm_s"].AtDefaultThreshold.F1 - fusion.Methods["simple_avg_active_layers"].AtDefaultThreshold.F1,
		"note": "融合分数未作为生产硬决策依据（生产仍按敏感类型命中决策）；本表只报告同候选同层上的分数对比与排序/阈值表现，未测出增益则保持可选项。",
	}

	outPath := os.Getenv("D17_OUTPUT_JSON")
	if outPath != "" {
		ev := d17Evidence{
			Experiment: "d17_devset_ablation", Tier: "seed", ClaimEligible: false,
			DatasetRole:     "development_set_for_debugging_not_frozen_test",
			LabelRule:       "normal_code 共20条非敏感负例：12条普通代码/配置/文档（不含敏感串）+ 8条由上下文明确标注为业务编号（订单号/物流单号/工号/学号/版本号/发票号/编号/验证码）的同形状数字串，语义上不是手机号/银行卡/IP/凭证，故标注为非敏感负例；常规/变形敏感样本均嵌入合成手机号、银行卡、身份证或凭证串。",
			PipelineVersion: SecurityLabPipelineVersion,
			SampleCount:     len(samples), CategoryCounts: counts,
			LLMUsed: false, OllamaRequired: false,
			Profiles: profilesOut, FusionComparison: fusion, DecisionSummary: recommendation,
		}
		b, err := json.MarshalIndent(ev, "", "  ")
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(outPath, append(b, '\n'), 0644); err != nil {
			t.Fatalf("write D17 evidence JSON: %v", err)
		}
		t.Logf("D17 evidence written to %s", outPath)
	} else {
		// Default go test: verify core profiles and fusion execute deterministically on all 60 samples.
		for _, p := range profilesOut {
			if p.Metrics.N != 60 {
				t.Fatalf("profile %s evaluated %d samples", p.Profile, p.Metrics.N)
			}
		}
		if len(fusion.LayerConfidences) != 60 {
			t.Fatalf("fusion layer confidences count %d", len(fusion.LayerConfidences))
		}
	}
}
