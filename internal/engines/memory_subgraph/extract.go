package memory_subgraph

import (
	"crypto/sha1"
	"encoding/hex"
	"regexp"
	"sort"
	"strings"
)

// 本文件的职责：把一条情景事件（护理记录原文）抽成 Gs 语义实体与事实边。
//
// 为什么是规则而不是模型：演示链路要求同一段文字在任何机器、任何时间都产出
// 同一张图（否则「可复跑」不成立），且抽取结果必须能逐条回溯到原文。规则表
// 恰好满足这两点；模型只用于后续阶段的关系补全，不进入这条写入路径。
//
// 抽取范围刻意收敛：只认真实护理记录里稳定出现的四类实体（老人、症状、药物、
// 疾病、护理行为），抽不到就返回空，宁缺毋滥。抽不到不报错——上游只把结果
// 当成「图是否点亮」，不当成「文本是否有效」的判定。

// 词表按长度降序匹配，避免「血压」先命中「血压高」的前缀导致漏实体。
var (
	symptomLexicon = sortedByLengthDesc([]string{
		"呼吸困难", "食欲下降", "血压偏高", "血压偏低", "血糖偏高", "血糖偏低",
		"头晕", "头痛", "胸闷", "心悸", "乏力", "失眠", "水肿", "跌倒",
		"咳嗽", "发热", "疼痛", "便秘", "腹泻", "呕吐", "气促", "眩晕",
	})
	drugLexicon = sortedByLengthDesc([]string{
		"硝苯地平", "氨氯地平", "二甲双胍", "阿司匹林", "氯吡格雷",
		"美托洛尔", "华法林", "胰岛素", "他汀", "降压药", "降糖药",
	})
	diseaseLexicon = sortedByLengthDesc([]string{
		"阿尔茨海默", "骨质疏松", "慢阻肺", "帕金森", "冠心病", "脑梗",
		"高血压", "糖尿病", "痴呆", "心衰",
	})
	careActionLexicon = sortedByLengthDesc([]string{
		"测血压", "测血糖", "翻身", "换药", "喂药", "查房", "巡诊", "随访", "通知", "记录",
	})
)

// elderPattern 匹配「张秀兰老人」这类写法，只取姓名部分。
//
// 两点约束：
//  1. 长度限定 2–3 个汉字；
//  2. 姓名前必须是标点、空白或行首——否则「护理员王芳老人」会把「员王芳」
//     当成姓名。宁可漏抽，也不要在图里出现半截姓名。
var elderPattern = regexp.MustCompile(`(?:^|[，。；：、\s（(])([\p{Han}]{2,3})(?:老人|爷爷|奶奶|长者)`)


// ExtractResult 是一条情景事件的抽取结果。
type ExtractResult struct {
	Entities []*SemanticEntity
	Edges    []*FactEdge
}

// Empty 判断是否没有抽到任何实体。
func (r ExtractResult) Empty() bool { return len(r.Entities) == 0 }

// ExtractFromEpisode 从情景事件内容中抽取实体与边。
//
// 所有实体的 Episodes 都指向同一条情景事件，保证「任何语义结论都能回溯到原文」；
// 实体 ID 由 owner+类别+名称 决定，同一老人多次提及同一实体时会合并到同一节点，
// 而不是每写一次记忆就多一个孤立点。
func ExtractFromEpisode(content, ownerID, episodeID string) ExtractResult {
	content = strings.TrimSpace(content)
	if content == "" || ownerID == "" || episodeID == "" {
		return ExtractResult{}
	}
	if !containsHan(content) {
		// 纯英文/数字内容（例如 Agent 工具日志）不进入护理词表抽取，
		// 否则会把 "record" 之类的词误判成护理行为。
		return ExtractResult{}
	}

	entities := make(map[string]*SemanticEntity, 8)
	addEntity := func(name string, kind EntityKind, confidence float64) *SemanticEntity {
		if name == "" {
			return nil
		}
		id := entityID(ownerID, kind, name)
		existing, ok := entities[id]
		if ok {
			// 同一名称在一条记录里重复出现时，只保留更高置信度。
			if confidence > existing.Confidence {
				existing.Confidence = confidence
			}
			return existing
		}
		entity := &SemanticEntity{
			ID:         id,
			OwnerID:    ownerID,
			Name:       name,
			Kind:       kind,
			Episodes:   []string{episodeID},
			Confidence: confidence,
		}
		entities[id] = entity
		return entity
	}

	elders := make([]*SemanticEntity, 0, 1)
	for _, name := range elderPattern.FindAllStringSubmatch(content, -1) {
		if len(name) > 1 {
			if entity := addEntity(name[1], EntityElder, 0.8); entity != nil {
				elders = append(elders, entity)
			}
		}
	}
	symptoms := markLexicon(content, symptomLexicon, EntitySymptom, 0.9, addEntity)
	drugs := markLexicon(content, drugLexicon, EntityDrug, 0.9, addEntity)
	diseases := markLexicon(content, diseaseLexicon, EntityDisease, 0.9, addEntity)
	actions := markLexicon(content, careActionLexicon, EntityCareAction, 0.85, addEntity)

	if len(entities) == 0 {
		return ExtractResult{}
	}

	edges := make([]*FactEdge, 0, 12)
	addEdge := func(source, target *SemanticEntity, relation string, weight float64) {
		if source == nil || target == nil || source.ID == target.ID {
			return
		}
		if len(edges) >= maxEdgesPerEpisode {
			return
		}
		edges = append(edges, &FactEdge{
			ID:         edgeID(ownerID, source.ID, target.ID, relation),
			OwnerID:    ownerID,
			Source:     source.ID,
			Target:     target.ID,
			Relation:   relation,
			Weight:     weight,
			Episodes:   []string{episodeID},
			Confidence: round2(minFloat(source.Confidence, target.Confidence)),
		})
	}

	// 用药语境：只有原文出现「服/吃/用药/给药」时，才把药物连到老人身上。
	// 否则「既往高血压病史，备有降压药」会被误读成「老人正在服用」。
	medicationContext := strings.Contains(content, "服") || strings.Contains(content, "吃") ||
		strings.Contains(content, "用药") || strings.Contains(content, "给药")

	for _, elder := range elders {
		for _, symptom := range symptoms {
			addEdge(elder, symptom, "主诉", 0.9)
		}
		for _, disease := range diseases {
			addEdge(elder, disease, "患有", 0.85)
		}
		if medicationContext {
			for _, drug := range drugs {
				addEdge(elder, drug, "在服", 0.8)
			}
		}
		for _, action := range actions {
			addEdge(action, elder, "执行于", 0.7)
		}
	}
	for _, drug := range drugs {
		for _, symptom := range symptoms {
			addEdge(drug, symptom, "用于缓解", 0.75)
		}
		for _, disease := range diseases {
			addEdge(drug, disease, "治疗", 0.8)
		}
	}

	// 输出顺序固定，便于比对与复跑。
	result := ExtractResult{
		Entities: make([]*SemanticEntity, 0, len(entities)),
		Edges:    edges,
	}
	for _, entity := range entities {
		result.Entities = append(result.Entities, entity)
	}
	sort.Slice(result.Entities, func(i, j int) bool { return result.Entities[i].ID < result.Entities[j].ID })
	sort.Slice(result.Edges, func(i, j int) bool { return result.Edges[i].ID < result.Edges[j].ID })
	return result
}

const maxEdgesPerEpisode = 16

// markLexicon 扫描词表，返回命中的实体列表（按词表顺序，长度降序）。
//
// 采用包含匹配而不是分词：护理记录里这些词几乎不会作为更长词的一部分出现，
// 且「血压偏高」这类组合已经在词表里排在「血压」之前，先匹配长词即可。
func markLexicon(content string, lexicon []string, kind EntityKind, confidence float64,
	add func(string, EntityKind, float64) *SemanticEntity) []*SemanticEntity {

	matches := make([]*SemanticEntity, 0, 4)
	seen := make(map[string]struct{}, 4)
	for _, term := range lexicon {
		if !strings.Contains(content, term) {
			continue
		}
		if _, ok := seen[term]; ok {
			continue
		}
		seen[term] = struct{}{}
		if entity := add(term, kind, confidence); entity != nil {
			matches = append(matches, entity)
		}
	}
	return matches
}

func entityID(ownerID string, kind EntityKind, name string) string {
	return "ent-" + shortHash(ownerID+"|"+string(kind)+"|"+name)
}

func edgeID(ownerID, source, target, relation string) string {
	return "edge-" + shortHash(ownerID+"|"+source+"|"+target+"|"+relation)
}

func shortHash(input string) string {
	sum := sha1.Sum([]byte(input))
	return hex.EncodeToString(sum[:])[:16]
}

func containsHan(text string) bool {
	for _, r := range text {
		if r >= 0x4E00 && r <= 0x9FFF {
			return true
		}
	}
	return false
}

func sortedByLengthDesc(words []string) []string {
	out := append([]string(nil), words...)
	sort.SliceStable(out, func(i, j int) bool { return len(out[i]) > len(out[j]) })
	return out
}

func minFloat(a, b float64) float64 {
	if a < b {
		return a
	}
	return b
}

func round2(value float64) float64 {
	return float64(int(value*100+0.5)) / 100
}
