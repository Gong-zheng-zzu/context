// Package bm25 provides a small, deterministic, in-process lexical index.
//
// It is intentionally dependency free so the offline competition runtime can
// use the same retrieval contract when an external search service is absent.
package bm25

import (
	"context"
	"math"
	"sort"
	"strconv"
	"strings"
	"sync"
	"unicode"
)

// Document is the tenant-scoped unit stored in the index.
type Document struct {
	DocID       string
	UserID      string
	TenantID    string
	WorkspaceID string
	SessionID   string
	Title       string
	Content     string
	Fields      map[string]string
}

// Result is a ranked lexical match. Score is the raw BM25 score plus a small
// phrase boost; callers should not compare it with vector cosine scores.
type Result struct {
	DocID       string
	TenantID    string
	WorkspaceID string
	Title       string
	Content     string
	Score       float64
	Rank        int
	Metadata    map[string]interface{}
}

// SearchRequest fixes the security scope at query time. Empty tenant or
// workspace values intentionally match nothing when the index is scoped.
type SearchRequest struct {
	Query       string
	TenantID    string
	WorkspaceID string
	UserID      string
	SessionID   string
	Limit       int
}

type posting struct {
	tf int
}

type indexedDoc struct {
	doc    Document
	terms  map[string]int
	length int
	phrase string
}

// Index is safe for concurrent reads and writes. Documents are keyed by their
// full security scope so equal doc IDs from different tenants cannot replace
// one another.
type Index struct {
	mu       sync.RWMutex
	docs     map[string]indexedDoc
	postings map[string]map[string]posting
	totalLen int
	// global statistics are computed only from the requested scope. This keeps
	// scores stable when another tenant adds documents to the shared index.
}

func NewIndex() *Index {
	return &Index{docs: make(map[string]indexedDoc), postings: make(map[string]map[string]posting)}
}

func (idx *Index) Add(doc Document) {
	if idx == nil || strings.TrimSpace(doc.DocID) == "" {
		return
	}
	doc.DocID = strings.TrimSpace(doc.DocID)
	terms := analyze(doc.Title, doc.Content, doc.Fields)
	all := make(map[string]int)
	for term, count := range terms.title {
		all[term] += 2 * count // title field weight
	}
	for term, count := range terms.content {
		all[term] += count
	}
	for term, count := range terms.fields {
		all[term] += count
	}
	entry := indexedDoc{doc: doc, terms: all, length: sumTerms(all), phrase: strings.ToLower(strings.TrimSpace(doc.Title + " " + doc.Content))}

	idx.mu.Lock()
	defer idx.mu.Unlock()
	key := scopedKey(doc.TenantID, doc.WorkspaceID, doc.SessionID, doc.DocID)
	idx.removeLocked(key)
	idx.docs[key] = entry
	idx.totalLen += entry.length
	for term, count := range all {
		if idx.postings[term] == nil {
			idx.postings[term] = make(map[string]posting)
		}
		idx.postings[term][key] = posting{tf: count}
	}
}

func (idx *Index) Upsert(doc Document) { idx.Add(doc) }

func (idx *Index) Remove(docID string) {
	if idx == nil {
		return
	}
	idx.mu.Lock()
	defer idx.mu.Unlock()
	docID = strings.TrimSpace(docID)
	for key, entry := range idx.docs {
		if entry.doc.DocID == docID {
			idx.removeLocked(key)
		}
	}
}

// RemoveScoped removes exactly one document from its server-derived scope.
func (idx *Index) RemoveScoped(tenantID, workspaceID, sessionID, docID string) {
	if idx == nil {
		return
	}
	idx.mu.Lock()
	defer idx.mu.Unlock()
	idx.removeLocked(scopedKey(tenantID, workspaceID, sessionID, docID))
}

// RemoveSession removes all indexed documents in a single tenant/workspace/session.
func (idx *Index) RemoveSession(tenantID, workspaceID, sessionID string) int {
	if idx == nil {
		return 0
	}
	idx.mu.Lock()
	defer idx.mu.Unlock()
	removed := 0
	for key, entry := range idx.docs {
		doc := entry.doc
		if doc.TenantID == tenantID && doc.WorkspaceID == workspaceID && doc.SessionID == sessionID {
			idx.removeLocked(key)
			removed++
		}
	}
	return removed
}

// RemoveSessionByUser removes documents owned by one authenticated user. It
// supports deployments where tenant IDs differ from JWT subjects.
func (idx *Index) RemoveSessionByUser(userID, sessionID string) int {
	if idx == nil {
		return 0
	}
	idx.mu.Lock()
	defer idx.mu.Unlock()
	removed := 0
	for key, entry := range idx.docs {
		if entry.doc.UserID == userID && entry.doc.SessionID == sessionID {
			idx.removeLocked(key)
			removed++
		}
	}
	return removed
}

func (idx *Index) CountSessionByUser(userID, sessionID string) int {
	if idx == nil {
		return 0
	}
	idx.mu.RLock()
	defer idx.mu.RUnlock()
	count := 0
	for _, entry := range idx.docs {
		if entry.doc.UserID == userID && entry.doc.SessionID == sessionID {
			count++
		}
	}
	return count
}

func scopedKey(tenantID, workspaceID, sessionID, docID string) string {
	parts := []string{tenantID, workspaceID, sessionID, docID}
	var key strings.Builder
	for _, part := range parts {
		key.WriteString(strconv.Itoa(len(part)))
		key.WriteByte(':')
		key.WriteString(part)
	}
	return key.String()
}

func (idx *Index) removeLocked(docID string) {
	entry, ok := idx.docs[docID]
	if !ok {
		return
	}
	delete(idx.docs, docID)
	idx.totalLen -= entry.length
	for term := range entry.terms {
		if docs := idx.postings[term]; docs != nil {
			delete(docs, docID)
			if len(docs) == 0 {
				delete(idx.postings, term)
			}
		}
	}
}

func (idx *Index) Search(ctx context.Context, req SearchRequest) []Result {
	if idx == nil || strings.TrimSpace(req.Query) == "" || req.Limit == 0 {
		return []Result{}
	}
	limit := req.Limit
	if limit < 0 || limit > 1000 {
		limit = 100
	}
	queryTerms := tokenize(req.Query)
	if len(queryTerms) == 0 {
		return []Result{}
	}

	idx.mu.RLock()
	defer idx.mu.RUnlock()
	scopedDocs := 0
	scopedTotalLen := 0
	for _, entry := range idx.docs {
		if scopeMatches(entry.doc, req) {
			scopedDocs++
			scopedTotalLen += entry.length
		}
	}
	avgLen := float64(scopedTotalLen) / math.Max(float64(scopedDocs), 1)
	const k1, b = 1.2, 0.75
	results := make([]Result, 0)
	seen := make(map[string]struct{})
	for _, term := range queryTerms {
		if err := ctx.Err(); err != nil {
			break
		}
		for key := range idx.postings[term] {
			if _, ok := seen[key]; ok {
				continue
			}
			entry, ok := idx.docs[key]
			if !ok || !scopeMatches(entry.doc, req) {
				continue
			}
			seen[key] = struct{}{}
			score := 0.0
			for _, qterm := range queryTerms {
				posting, exists := idx.postings[qterm][key]
				if !exists {
					continue
				}
				df := 0
				for key := range idx.postings[qterm] {
					if entry, ok := idx.docs[key]; ok && scopeMatches(entry.doc, req) {
						df++
					}
				}
				idf := math.Log(1 + (float64(scopedDocs)-float64(df)+0.5)/(float64(df)+0.5))
				tf := float64(posting.tf)
				norm := tf * (k1 + 1) / (tf + k1*(1-b+b*float64(entry.length)/math.Max(avgLen, 1)))
				score += idf * norm
			}
			phrase := strings.ToLower(strings.TrimSpace(req.Query))
			if phrase != "" && strings.Contains(entry.phrase, phrase) {
				score *= 1.15
			}
			results = append(results, Result{DocID: entry.doc.DocID, TenantID: entry.doc.TenantID, WorkspaceID: entry.doc.WorkspaceID, Title: entry.doc.Title, Content: entry.doc.Content, Score: score, Metadata: map[string]interface{}{"retrieval_source": "bm25"}})
		}
	}
	sort.SliceStable(results, func(i, j int) bool {
		if results[i].Score == results[j].Score {
			if results[i].TenantID != results[j].TenantID {
				return results[i].TenantID < results[j].TenantID
			}
			if results[i].WorkspaceID != results[j].WorkspaceID {
				return results[i].WorkspaceID < results[j].WorkspaceID
			}
			return results[i].DocID < results[j].DocID
		}
		return results[i].Score > results[j].Score
	})
	if len(results) > limit {
		results = results[:limit]
	}
	for i := range results {
		results[i].Rank = i + 1
	}
	return results
}

func scopeMatches(doc Document, req SearchRequest) bool {
	return strings.TrimSpace(req.TenantID) != "" && doc.TenantID == req.TenantID &&
		(strings.TrimSpace(req.WorkspaceID) == "" || doc.WorkspaceID == req.WorkspaceID) &&
		(req.UserID == "" || doc.UserID == req.UserID) &&
		(req.SessionID == "" || doc.SessionID == req.SessionID)
}

type analyzed struct{ title, content, fields map[string]int }

func analyze(title, content string, fields map[string]string) analyzed {
	a := analyzed{title: countTerms(title), content: countTerms(content), fields: make(map[string]int)}
	for _, value := range fields {
		for term, count := range countTerms(value) {
			a.fields[term] += count
		}
	}
	return a
}

func countTerms(s string) map[string]int {
	out := make(map[string]int)
	for _, term := range tokenize(s) {
		out[term]++
	}
	return out
}

func sumTerms(terms map[string]int) int {
	n := 0
	for _, count := range terms {
		n += count
	}
	return max(n, 1)
}

// tokenize keeps latin words and groups contiguous CJK runs into both a run
// token and overlapping bigrams. This gives useful matches for Chinese memory
// snippets without requiring a language-specific segmenter.
func tokenize(s string) []string {
	s = strings.ToLower(strings.TrimSpace(s))
	var out []string
	var latin strings.Builder
	flush := func() {
		if latin.Len() > 0 {
			out = append(out, latin.String())
			latin.Reset()
		}
	}
	runes := []rune(s)
	for i, r := range runes {
		switch {
		case unicode.IsLetter(r) && r < 128, unicode.IsDigit(r):
			latin.WriteRune(r)
		case unicode.Is(unicode.Han, r):
			flush()
			out = append(out, string(r))
			if i+1 < len(runes) && unicode.Is(unicode.Han, runes[i+1]) {
				out = append(out, string([]rune{r, runes[i+1]}))
			}
		default:
			flush()
		}
	}
	flush()
	return out
}

func max(a, b int) int {
	if a > b {
		return a
	}
	return b
}
