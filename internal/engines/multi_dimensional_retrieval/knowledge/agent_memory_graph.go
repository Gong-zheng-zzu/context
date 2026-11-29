package knowledge

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"regexp"
	"sort"
	"strings"
	"unicode"

	"github.com/neo4j/neo4j-go-driver/v5/neo4j"
)

// AgentMemoryScope must be constructed by the authenticated server, never by
// interpreting an arbitrary client's filters. Every path node and edge shares it.
type AgentMemoryScope struct {
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
	UserID      string `json:"user_id"`
	SessionID   string `json:"session_id"`
}

func (s AgentMemoryScope) Validate() error {
	for _, value := range []string{s.TenantID, s.WorkspaceID, s.UserID, s.SessionID} {
		if strings.TrimSpace(value) == "" {
			return errors.New("complete authenticated memory scope is required")
		}
	}
	return nil
}

func (s AgentMemoryScope) parameters() map[string]interface{} {
	return map[string]interface{}{"tenant_id": s.TenantID, "workspace_id": s.WorkspaceID, "user_id": s.UserID, "session_id": s.SessionID}
}

type AgentMemoryGraphHit struct {
	DocID         string                   `json:"doc_id"`
	Content       string                   `json:"content"`
	ContentSHA256 string                   `json:"content_sha256"`
	Score         float64                  `json:"score"`
	PathNodes     []map[string]interface{} `json:"path_nodes"`
	PathEdges     []map[string]interface{} `json:"path_edges"`
	PathLength    int64                    `json:"path_length"`
	Scope         AgentMemoryScope         `json:"scope"`
}

var agentMemoryTokenRE = regexp.MustCompile(`[\p{L}\p{N}_-]+`)

// AgentMemoryTerms is deterministic lexical evidence, not LLM-inferred facts.
func AgentMemoryTerms(content string) []string {
	seen := map[string]bool{}
	stop := map[string]bool{"the": true, "a": true, "an": true, "is": true, "was": true, "to": true, "for": true, "of": true, "and": true, "in": true, "on": true, "what": true, "which": true, "how": true, "with": true, "agent": true, "memory": true, "task": true, "record": true, "document": true}
	for _, term := range agentMemoryTokenRE.FindAllString(strings.ToLower(content), -1) {
		if len([]rune(term)) < 2 || stop[term] {
			continue
		}
		seen[term] = true
		runes := []rune(term)
		if len(runes) > 2 && unicode.Is(unicode.Han, runes[0]) {
			for i := 0; i+1 < len(runes); i++ {
				seen[string(runes[i:i+2])] = true
			}
		}
	}
	terms := make([]string, 0, len(seen))
	for term := range seen {
		terms = append(terms, term)
	}
	sort.Strings(terms)
	if len(terms) > 128 {
		terms = terms[:128]
	}
	return terms
}

// UpsertAgentMemoryDocument receives only the already-screened persisted text.
// Namespaced MERGE keys avoid the global Entity-name constraint in legacy data.
func (engine *Neo4jEngine) UpsertAgentMemoryDocument(ctx context.Context, scope AgentMemoryScope, docID, content string) error {
	if err := scope.Validate(); err != nil {
		return err
	}
	if strings.TrimSpace(docID) == "" {
		return errors.New("doc_id is required")
	}
	params := scope.parameters()
	params["doc_id"] = docID
	params["content"] = content
	params["terms"] = AgentMemoryTerms(content)
	digest := sha256.Sum256([]byte(content))
	params["content_sha256"] = hex.EncodeToString(digest[:])
	session := engine.driver.NewSession(ctx, neo4j.SessionConfig{DatabaseName: engine.config.Database})
	defer session.Close(ctx)
	_, err := session.ExecuteWrite(ctx, func(tx neo4j.ManagedTransaction) (interface{}, error) {
		result, err := tx.Run(ctx, `MERGE (d:AgentMemoryDocument {tenant_id:$tenant_id,workspace_id:$workspace_id,user_id:$user_id,session_id:$session_id,doc_id:$doc_id})
SET d.content=$content,d.content_sha256=$content_sha256,d.updated_at=datetime()
WITH d OPTIONAL MATCH (d)-[old:AGENT_MENTIONS]->() DELETE old
WITH DISTINCT d UNWIND $terms AS term
MERGE (t:AgentMemoryTerm {tenant_id:$tenant_id,workspace_id:$workspace_id,user_id:$user_id,session_id:$session_id,term:term})
MERGE (d)-[r:AGENT_MENTIONS]->(t)
SET r.tenant_id=$tenant_id,r.workspace_id=$workspace_id,r.user_id=$user_id,r.session_id=$session_id,r.doc_id=$doc_id
RETURN count(r) AS stored_terms`, params)
		if err != nil {
			return nil, err
		}
		return result.Consume(ctx)
	})
	return err
}

func agentMemoryGraphQuery(scope AgentMemoryScope, query string, limit int) (string, map[string]interface{}, error) {
	if err := scope.Validate(); err != nil {
		return "", nil, err
	}
	if limit <= 0 || limit > 100 {
		limit = 30
	}
	params := scope.parameters()
	params["terms"] = AgentMemoryTerms(query)
	params["limit"] = limit
	return `MATCH (anchor:AgentMemoryDocument)-[:AGENT_MENTIONS]->(term:AgentMemoryTerm)
WHERE anchor.tenant_id=$tenant_id AND anchor.workspace_id=$workspace_id AND anchor.user_id=$user_id AND anchor.session_id=$session_id
 AND term.term IN $terms
WITH anchor,count(DISTINCT term) AS matches
MATCH p=(anchor)-[:AGENT_MENTIONS*0..2]-(d:AgentMemoryDocument)
WHERE all(n IN nodes(p) WHERE n.tenant_id=$tenant_id AND n.workspace_id=$workspace_id AND n.user_id=$user_id AND n.session_id=$session_id)
 AND all(r IN relationships(p) WHERE r.tenant_id=$tenant_id AND r.workspace_id=$workspace_id AND r.user_id=$user_id AND r.session_id=$session_id)
WITH d,p,toFloat(matches)/(1.0+length(p)) AS score
ORDER BY score DESC,d.doc_id ASC
WITH d,head(collect({path:p,score:score})) AS best
RETURN d.doc_id AS doc_id,d.content AS content,d.content_sha256 AS content_sha256,best.score AS score,length(best.path) AS path_length,
 [n IN nodes(best.path) | {node_id:elementId(n),doc_id:n.doc_id,term:n.term,labels:labels(n),tenant_id:n.tenant_id,workspace_id:n.workspace_id,user_id:n.user_id,session_id:n.session_id}] AS path_nodes,
 [r IN relationships(best.path) | {edge_id:elementId(r),edge_type:type(r),doc_id:r.doc_id,tenant_id:r.tenant_id,workspace_id:r.workspace_id,user_id:r.user_id,session_id:r.session_id}] AS path_edges
ORDER BY score DESC,doc_id ASC LIMIT $limit`, params, nil
}

// SearchAgentMemory2Hop executes bounded traversal on the real Neo4j driver.
func (engine *Neo4jEngine) SearchAgentMemory2Hop(ctx context.Context, scope AgentMemoryScope, query string, limit int) ([]AgentMemoryGraphHit, error) {
	cypher, params, err := agentMemoryGraphQuery(scope, query, limit)
	if err != nil {
		return nil, err
	}
	session := engine.driver.NewSession(ctx, neo4j.SessionConfig{DatabaseName: engine.config.Database, AccessMode: neo4j.AccessModeRead})
	defer session.Close(ctx)
	result, err := session.Run(ctx, cypher, params)
	if err != nil {
		return nil, err
	}
	rows := []AgentMemoryGraphHit{}
	for result.Next(ctx) {
		rec := result.Record()
		id, _ := rec.Get("doc_id")
		content, _ := rec.Get("content")
		hash, _ := rec.Get("content_sha256")
		score, _ := rec.Get("score")
		length, _ := rec.Get("path_length")
		nodes, _ := rec.Get("path_nodes")
		edges, _ := rec.Get("path_edges")
		hit := AgentMemoryGraphHit{Scope: scope, PathNodes: []map[string]interface{}{}, PathEdges: []map[string]interface{}{}}
		hit.DocID, _ = id.(string)
		hit.Content, _ = content.(string)
		hit.ContentSHA256, _ = hash.(string)
		hit.Score, _ = score.(float64)
		hit.PathLength, _ = length.(int64)
		if list, ok := nodes.([]interface{}); ok {
			for _, v := range list {
				if m, ok := v.(map[string]interface{}); ok {
					hit.PathNodes = append(hit.PathNodes, m)
				}
			}
		}
		if list, ok := edges.([]interface{}); ok {
			for _, v := range list {
				if m, ok := v.(map[string]interface{}); ok {
					hit.PathEdges = append(hit.PathEdges, m)
				}
			}
		}
		rows = append(rows, hit)
	}
	return rows, result.Err()
}
