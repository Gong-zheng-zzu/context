package middleware

import (
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

// 回归用例：历史实现允许 role=demo 的未签名令牌通过 ParseToken。
// 这等价于“请求方自己声明身份即可通过认证”，本轮已移除该分支。
func TestParseTokenRejectsUnsignedDemoToken(t *testing.T) {
	t.Setenv("JWT_SECRET", "test-secret-for-demo-bypass-regression")
	token, err := jwt.NewWithClaims(jwt.SigningMethodNone, jwt.MapClaims{
		"user_id": "victim-user",
		"role":    "demo",
		"exp":     time.Now().Add(time.Hour).Unix(),
	}).SignedString(jwt.UnsafeAllowNoneSignatureType)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := ParseToken(token); err == nil {
		t.Fatal("unsigned demo token was accepted: demo bypass is back")
	}
}

func TestParseTokenAcceptsSignedToken(t *testing.T) {
	t.Setenv("JWT_SECRET", "test-secret-for-demo-bypass-regression")
	token, err := GenerateTokenWithRole("user-a", "ws-a", "caregiver")
	if err != nil {
		t.Fatal(err)
	}
	claims, err := ParseToken(token)
	if err != nil {
		t.Fatalf("signed token rejected: %v", err)
	}
	if claims.UserID != "user-a" || claims.Role != "caregiver" {
		t.Fatalf("unexpected claims: %+v", claims)
	}
}
