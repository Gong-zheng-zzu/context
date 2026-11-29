package middleware

import (
	"testing"
	"time"
)

// 回归用例：历史实现允许 role=demo 的未签名令牌通过 ParseToken。
// 这等价于“请求方自己声明身份即可通过认证”，本轮已移除该分支。
func TestParseTokenRejectsUnsignedDemoToken(t *testing.T) {
	token := unsignedNoneToken(map[string]interface{}{
		"user_id": "victim-user",
		"role":    "demo",
		"exp":     time.Now().Add(time.Hour).Unix(),
	})
	if _, err := ParseToken(token); err == nil {
		t.Fatal("unsigned demo token was accepted: demo bypass is back")
	}
}

func TestParseTokenAcceptsSignedToken(t *testing.T) {
	t.Setenv("JWT_SECRET", "test-secret-for-demo-bypass-regression")
	token := mustToken(t, "user-a", "ws-a", "caregiver")
	claims, err := ParseToken(token)
	if err != nil {
		t.Fatalf("signed token rejected: %v", err)
	}
	if claims.UserID != "user-a" || claims.Role != "caregiver" {
		t.Fatalf("unexpected claims: %+v", claims)
	}
}
