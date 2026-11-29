package middleware

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

func issueToken(t *testing.T, userID, role string) string {
	t.Helper()
	t.Setenv("JWT_SECRET", "test-secret-key-for-revocation-32b")
	token, err := GenerateTokenWithRole(userID, "ws-1", role)
	if err != nil {
		t.Fatalf("GenerateTokenWithRole() error = %v", err)
	}
	return token
}

func requestWithToken(token string) (*gin.Context, *httptest.ResponseRecorder) {
	gin.SetMode(gin.TestMode)
	recorder := httptest.NewRecorder()
	context, _ := gin.CreateTestContext(recorder)
	request := httptest.NewRequest(http.MethodGet, "/api/v1/memory/retrieve", nil)
	request.Header.Set("Authorization", "Bearer "+token)
	context.Request = request
	return context, recorder
}

func TestRevokeTokenBlocksReplay(t *testing.T) {
	ResetRevocations()
	t.Cleanup(ResetRevocations)

	token := issueToken(t, "user_1", "caregiver")

	// 注销前：令牌可用
	context, recorder := requestWithToken(token)
	JWTAuth()(context)
	if recorder.Code == http.StatusUnauthorized {
		t.Fatalf("注销前不应拒绝，body=%s", recorder.Body.String())
	}

	jti, err := RevokeToken(token)
	if err != nil {
		t.Fatalf("RevokeToken() error = %v", err)
	}
	if jti == "" {
		t.Fatal("应返回被吊销的 jti")
	}

	// 注销后：同一枚令牌必须被拒绝
	context, recorder = requestWithToken(token)
	JWTAuth()(context)
	if recorder.Code != http.StatusUnauthorized {
		t.Fatalf("注销后重放应 401，实际 %d", recorder.Code)
	}
	if !IsRevoked(jti) {
		t.Fatal("吊销表未记录该 jti")
	}
}

func TestRevokeTokenDoesNotAffectOtherSessions(t *testing.T) {
	ResetRevocations()
	t.Cleanup(ResetRevocations)

	first := issueToken(t, "user_1", "caregiver")
	second := issueToken(t, "user_1", "caregiver")
	if first == second {
		t.Fatal("同一用户两次签发的令牌必须不同")
	}

	if _, err := RevokeToken(first); err != nil {
		t.Fatalf("RevokeToken() error = %v", err)
	}

	context, recorder := requestWithToken(second)
	JWTAuth()(context)
	if recorder.Code == http.StatusUnauthorized {
		t.Fatalf("吊销一枚令牌不应影响另一台设备的会话，body=%s", recorder.Body.String())
	}
}

func TestRevocationExpiresWithToken(t *testing.T) {
	ResetRevocations()
	t.Cleanup(ResetRevocations)

	RevokeJTI("expired-jti", time.Now().Add(-time.Minute))
	if IsRevoked("expired-jti") {
		t.Fatal("已过期的吊销条目不应继续生效")
	}
}

func TestRevokeTokenRejectsTamperedSignature(t *testing.T) {
	ResetRevocations()
	t.Cleanup(ResetRevocations)

	token := issueToken(t, "user_1", "caregiver")
	if _, err := RevokeToken(token + "x"); err == nil {
		t.Fatal("签名被改动的令牌不应被接受")
	}
}
