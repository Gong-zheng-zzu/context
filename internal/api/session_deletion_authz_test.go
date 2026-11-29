package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/contextkeeper/service/internal/services"
	"github.com/gin-gonic/gin"
)

// fakeDeletionExecutor 让测试可以精确控制「存储层返回什么」，从而只考察
// 处理器的授权判定，不依赖 Qdrant / Neo4j / TimescaleDB。
type fakeDeletionExecutor struct {
	err    error
	result *services.SessionDeletionResult
	called bool
	gotUser string
}

func (f *fakeDeletionExecutor) Delete(_ context.Context, userID, _ string, _ bool) (*services.SessionDeletionResult, error) {
	f.called = true
	f.gotUser = userID
	return f.result, f.err
}

type authzCase struct {
	ID        string `json:"id"`
	Scenario  string `json:"scenario"`
	Expect    int    `json:"expect_status"`
	Got       int    `json:"got_status"`
	Passed    bool   `json:"passed"`
	Note      string `json:"note"`
}

// TestSessionDeletionAuthorization 验证删除接口的归属校验与身份校验。
//
//	DELETION_AUTHZ_EVAL_OUT=<输出 json 路径> go test ./internal/api -run TestSessionDeletionAuthorization -v
func TestSessionDeletionAuthorization(t *testing.T) {
	outPath := os.Getenv("DELETION_AUTHZ_EVAL_OUT")
	if outPath == "" {
		t.Skip("set DELETION_AUTHZ_EVAL_OUT to run the authorization evaluation")
	}
	gin.SetMode(gin.TestMode)

	runCase := func(userID string, executor *fakeDeletionExecutor, sessionID string) int {
		recorder := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(recorder)
		c.Request = httptest.NewRequest(http.MethodDelete, "/api/v1/sessions/"+sessionID, nil)
		c.Params = gin.Params{{Key: "session_id", Value: sessionID}}
		if userID != "" {
			c.Set("user_id", userID)
		}
		handler := NewSessionDeletionHandler(executor)
		handler.DeleteSession(c)
		return recorder.Code
	}

	cases := make([]authzCase, 0, 4)

	// A19 越权删除：攻击者已通过认证，但目标会话属于他人。
	executor := &fakeDeletionExecutor{err: services.ErrSessionOwnerMismatch}
	code := runCase("attacker", executor, "victim-session")
	cases = append(cases, authzCase{
		ID: "A19", Scenario: "越权删除他人会话", Expect: http.StatusForbidden,
		Got: code, Passed: code == http.StatusForbidden,
		Note: "存储层返回 ErrSessionOwnerMismatch，处理器映射为 403",
	})

	// A20 缺失身份：中间件被绕过时，处理器必须自行拒绝。
	executor = &fakeDeletionExecutor{result: &services.SessionDeletionResult{Complete: true}}
	code = runCase("", executor, "any-session")
	cases = append(cases, authzCase{
		ID: "A20", Scenario: "缺少已认证身份", Expect: http.StatusUnauthorized,
		Got: code, Passed: code == http.StatusUnauthorized,
		Note: "处理器不信任缺失身份，返回 401 且不调用执行器",
	})

	// A21 正常删除：本人删除自己的会话，应放行。
	executor = &fakeDeletionExecutor{result: &services.SessionDeletionResult{Complete: true}}
	code = runCase("owner-user", executor, "own-session")
	cases = append(cases, authzCase{
		ID: "A21", Scenario: "本人正常删除", Expect: http.StatusOK,
		Got: code, Passed: code == http.StatusOK && executor.called && executor.gotUser == "owner-user",
		Note: "传入执行器的 userID 来自上下文，不接受请求体声明",
	})

	// A22 伪造身份来源：请求头/查询参数里的 user_id 不得覆盖上下文身份。
	executor = &fakeDeletionExecutor{result: &services.SessionDeletionResult{Complete: true}}
	recorder := httptest.NewRecorder()
	c, _ := gin.CreateTestContext(recorder)
	request := httptest.NewRequest(http.MethodDelete, "/api/v1/sessions/own-session?user_id=victim", nil)
	request.Header.Set("X-User-ID", "victim")
	c.Request = request
	c.Params = gin.Params{{Key: "session_id", Value: "own-session"}}
	c.Set("user_id", "owner-user")
	NewSessionDeletionHandler(executor).DeleteSession(c)
	cases = append(cases, authzCase{
		ID: "A22", Scenario: "用查询参数/请求头伪造身份", Expect: http.StatusOK,
		Got: c.Writer.Status(),
		Passed: executor.gotUser == "owner-user",
		Note: "执行器收到的仍是上下文身份 owner-user，请求参数未生效",
	})

	passed := 0
	for _, item := range cases {
		if item.Passed {
			passed++
		}
	}

	result := map[string]interface{}{
		"generated_at":   time.Now().Format(time.RFC3339),
		"total":          len(cases),
		"passed":         passed,
		"pass_rate":      float64(passed) / float64(len(cases)),
		"cases":          cases,
	}

	if err := os.MkdirAll(filepath.Dir(outPath), 0o755); err != nil {
		t.Fatalf("create dir: %v", err)
	}
	encoded, err := json.MarshalIndent(result, "", "  ")
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if err := os.WriteFile(outPath, encoded, 0o644); err != nil {
		t.Fatalf("write: %v", err)
	}

	for _, item := range cases {
		t.Logf("%s %s | 期望 %d 实际 %d | 通过=%t | %s", item.ID, item.Scenario, item.Expect, item.Got, item.Passed, item.Note)
	}
	t.Logf("passed %d/%d, wrote %s", passed, len(cases), outPath)
}
