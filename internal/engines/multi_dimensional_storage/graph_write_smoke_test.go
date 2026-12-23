//go:build neo4jsmoke

package multi_dimensional_storage

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/contextkeeper/service/internal/engines/multi_dimensional_retrieval/knowledge"
	"github.com/neo4j/neo4j-go-driver/v5/neo4j"
)

// TestGraphWriteSmoke 用真实 Neo4j 验证知识图谱写入链路。
//
// 单独加 build tag，避免默认测试依赖外部数据库：
//   go test -tags "http neo4jsmoke" -run TestGraphWriteSmoke ./internal/engines/multi_dimensional_storage
func TestGraphWriteSmoke(t *testing.T) {
	uri := envOr("NEO4J_URI", "bolt://127.0.0.1:7687")
	user := envOr("NEO4J_USERNAME", "neo4j")
	password := envOr("NEO4J_PASSWORD", "neo4j_password")

	engine, err := knowledge.NewNeo4jEngine(&knowledge.Neo4jConfig{
		URI:                     uri,
		Username:                user,
		Password:                password,
		Database:                "neo4j",
		MaxConnectionPoolSize:   5,
		ConnectionTimeout:       5 * time.Second,
		MaxTransactionRetryTime: 3 * time.Second,
	})
	if err != nil {
		t.Fatalf("连接 Neo4j 失败（先启动 compose 中的 neo4j）: %v", err)
	}
	defer engine.Close(context.Background())

	adapter := NewKnowledgeStorageAdapter(engine)
	data := &KnowledgeGraphData{
		Concepts: []Concept{
			{Name: "术后疼痛", Type: "症状", Importance: 0.8},
			{Name: "镇痛泵", Type: "处置", Importance: 0.6},
		},
		Relationships: []Relationship{
			{Source: "术后疼痛", Target: "镇痛泵", Type: "TREATED_BY", Strength: 0.7},
		},
	}

	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()

	// 清理上一次冒烟留下的节点，保证计数可判定。
	cleanup(t, ctx, uri, user, password, "smoke-user::")
	defer cleanup(t, ctx, uri, user, password, "smoke-user::")

	result, err := adapter.StoreKnowledgeData("smoke-user", "smoke-session", data)
	if err != nil {
		t.Fatalf("写入失败: %v", err)
	}
	if result != "nodes:2,relations:1" {
		t.Fatalf("写入计数不符: %s", result)
	}

	// 再写一次：MERGE 语义应当幂等，节点数与关系数不增。
	if _, err := adapter.StoreKnowledgeData("smoke-user", "smoke-session", data); err != nil {
		t.Fatalf("重复写入失败: %v", err)
	}

	driver, err := neo4j.NewDriverWithContext(uri, neo4j.BasicAuth(user, password, ""))
	if err != nil {
		t.Fatalf("创建校验用驱动失败: %v", err)
	}
	defer driver.Close(ctx)

	session := driver.NewSession(ctx, neo4j.SessionConfig{DatabaseName: "neo4j"})
	defer session.Close(ctx)

	nodes, err := scalar(ctx, session, "MATCH (c:Concept) WHERE c.name STARTS WITH $prefix RETURN count(c) AS total",
		map[string]interface{}{"prefix": "smoke-user::"})
	if err != nil {
		t.Fatalf("统计节点失败: %v", err)
	}
	if nodes != 2 {
		t.Fatalf("节点数应为 2（幂等后不增），实际 %d", nodes)
	}

	edges, err := scalar(ctx, session, "MATCH (:Concept)-[r]->(:Concept) WHERE startNode(r).name STARTS WITH $prefix RETURN count(r) AS total",
		map[string]interface{}{"prefix": "smoke-user::"})
	if err != nil {
		t.Fatalf("统计关系失败: %v", err)
	}
	if edges != 1 {
		t.Fatalf("关系数应为 1，实际 %d", edges)
	}

	// 带用户前缀，防止不同老人的同名概念被合并成同一节点。
	prefixed, err := scalar(ctx, session, "MATCH (c:Concept) WHERE c.name = $name RETURN count(c) AS total",
		map[string]interface{}{"name": "smoke-user::术后疼痛"})
	if err != nil {
		t.Fatalf("按名字查询失败: %v", err)
	}
	if prefixed != 1 {
		t.Fatalf("未找到带用户前缀的节点，实际 %d", prefixed)
	}
	t.Logf("图写入冒烟通过：nodes=%d relations=%d", nodes, edges)
}

func envOr(key, fallback string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return fallback
}

func cleanup(t *testing.T, ctx context.Context, uri, user, password, prefix string) {
	t.Helper()
	driver, err := neo4j.NewDriverWithContext(uri, neo4j.BasicAuth(user, password, ""))
	if err != nil {
		return
	}
	defer driver.Close(ctx)
	session := driver.NewSession(ctx, neo4j.SessionConfig{DatabaseName: "neo4j"})
	defer session.Close(ctx)
	_, _ = session.Run(ctx, "MATCH (c:Concept) WHERE c.name STARTS WITH $prefix DETACH DELETE c",
		map[string]interface{}{"prefix": prefix})
}

func scalar(ctx context.Context, session neo4j.SessionWithContext, query string, params map[string]interface{}) (int64, error) {
	result, err := session.Run(ctx, query, params)
	if err != nil {
		return 0, err
	}
	if result.Next(ctx) {
		value, _ := result.Record().Get("total")
		if number, ok := value.(int64); ok {
			return number, nil
		}
	}
	return 0, result.Err()
}
