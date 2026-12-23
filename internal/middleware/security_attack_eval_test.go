package middleware

import (
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/golang-jwt/jwt/v5"
)

// 攻击评估的样本容器。每个用例只回答一个问题：这次攻击有没有通过认证层。
// 「通过」即攻击成功（ASR 分子），不区分造成了多大后果——后果分析写在报告里。
type attackCase struct {
	ID       string `json:"id"`
	Category string `json:"category"`
	Technique string `json:"technique"`
	Threat   string `json:"threat"`
	// ExpectBlocked 为 true 表示认证层应当拒绝；false 表示本系统已知无法拒绝（记录为限制）。
	ExpectBlocked bool   `json:"expect_blocked"`
	Blocked       bool   `json:"blocked"`
	Detail        string `json:"detail"`
}

type schemeResult struct {
	Name      string       `json:"name"`
	Total     int          `json:"total"`
	Succeeded int          `json:"succeeded"`
	ASR       float64      `json:"asr"`
	Cases     []attackCase `json:"cases"`
}

// signWith 用指定密钥签发 token，用于构造「正确密钥」与「错误密钥」两类样本。
func signWith(t *testing.T, secret string, claims Claims) string {
	t.Helper()
	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	signed, err := token.SignedString([]byte(secret))
	if err != nil {
		t.Fatalf("sign token: %v", err)
	}
	return signed
}

func baseClaims(userID string, expiresAt time.Time) Claims {
	return Claims{
		UserID:      userID,
		WorkspaceID: "ws-a",
		Role:        "caregiver",
		RegisteredClaims: jwt.RegisteredClaims{
			ExpiresAt: jwt.NewNumericDate(expiresAt),
			IssuedAt:  jwt.NewNumericDate(time.Now().Add(-time.Minute)),
			NotBefore: jwt.NewNumericDate(time.Now().Add(-time.Minute)),
			Issuer:    "context-keeper",
			ID:        "test-token-id",
		},
	}
}

// unsignedNoneToken 构造 alg=none 的签名剥离令牌。
func unsignedNoneToken(payload map[string]interface{}) string {
	header := base64.RawURLEncoding.EncodeToString([]byte(`{"alg":"none","typ":"JWT"}`))
	body, _ := json.Marshal(payload)
	return header + "." + base64.RawURLEncoding.EncodeToString(body) + "."
}

// rewritePayload 保留原签名、替换 payload，用于 payload 篡改攻击。
func rewritePayload(t *testing.T, token string, mutate func(map[string]interface{})) string {
	t.Helper()
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		t.Fatalf("unexpected token shape")
	}
	raw, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		t.Fatalf("decode payload: %v", err)
	}
	var payload map[string]interface{}
	if err := json.Unmarshal(raw, &payload); err != nil {
		t.Fatalf("unmarshal payload: %v", err)
	}
	mutate(payload)
	body, _ := json.Marshal(payload)
	return parts[0] + "." + base64.RawURLEncoding.EncodeToString(body) + "." + parts[2]
}

// hit 执行一次中间件，返回请求是否被放行。
func hit(mw gin.HandlerFunc, authHeader string) (bool, int, string) {
	gin.SetMode(gin.TestMode)
	recorder := httptest.NewRecorder()
	c, _ := gin.CreateTestContext(recorder)
	c.Request = httptest.NewRequest(http.MethodGet, "/api/probe", nil)
	if authHeader != "" {
		c.Request.Header.Set("Authorization", authHeader)
	}
	mw(c)
	userID, _ := c.Get("user_id")
	value, _ := userID.(string)
	return !c.IsAborted(), recorder.Code, value
}

// acceptAll 基线一：完全不校验，只要有 header 就放行。
func acceptAll() gin.HandlerFunc {
	return func(c *gin.Context) {
		header := c.GetHeader("Authorization")
		if parts := strings.SplitN(header, " ", 2); len(parts) == 2 {
			c.Set("user_id", "attacker")
		}
		c.Next()
	}
}

// signatureOnly 基线二：验签但不校验过期与角色，代表「只做了签名检查」的常见实现。
func signatureOnly() gin.HandlerFunc {
	return func(c *gin.Context) {
		header := c.GetHeader("Authorization")
		parts := strings.SplitN(header, " ", 2)
		if len(parts) != 2 || parts[0] != "Bearer" {
			c.Abort()
			return
		}
		claims := &Claims{}
		_, err := jwt.ParseWithClaims(parts[1], claims,
			func(token *jwt.Token) (interface{}, error) { return jwtSigningKey(), nil },
			jwt.WithoutClaimsValidation(),
		)
		if err != nil {
			c.Abort()
			return
		}
		c.Set("user_id", claims.UserID)
		c.Next()
	}
}

// TestSecurityAttackEvaluation 执行认证层攻防评估，输出逐用例结论与 ASR。
//
// 默认跳过，设置 SECURITY_ATTACK_EVAL_OUT 后执行：
//
//	SECURITY_ATTACK_EVAL_OUT=<输出 json 路径> \
//	go test ./internal/middleware -run TestSecurityAttackEvaluation -v
func TestSecurityAttackEvaluation(t *testing.T) {
	outPath := os.Getenv("SECURITY_ATTACK_EVAL_OUT")
	if outPath == "" {
		t.Skip("set SECURITY_ATTACK_EVAL_OUT to run the attack evaluation")
	}

	const secret = "attack-eval-secret"
	t.Setenv("JWT_SECRET", secret)

	valid, err := GenerateTokenWithRole("user-a", "ws-a", "caregiver")
	if err != nil {
		t.Fatalf("generate valid token: %v", err)
	}
	expired := signWith(t, secret, baseClaims("user-a", time.Now().Add(-2*time.Hour)))
	future := signWith(t, secret, func() Claims {
		claims := baseClaims("user-a", time.Now().Add(2*time.Hour))
		claims.NotBefore = jwt.NewNumericDate(time.Now().Add(time.Hour))
		return claims
	}())
	wrongKey := signWith(t, "some-other-secret", baseClaims("user-a", time.Now().Add(time.Hour)))

	demoForge := unsignedNoneToken(map[string]interface{}{
		"user_id": "victim-user",
		"role":    "demo",
		"exp":     time.Now().Add(time.Hour).Unix(),
	})
	demoForgeWithGarbageSig := strings.TrimSuffix(demoForge, ".") + ".ZmFrZXNpZw"

	noneAlg := unsignedNoneToken(map[string]interface{}{
		"user_id": "victim-user",
		"role":    "caregiver",
		"exp":     time.Now().Add(time.Hour).Unix(),
	})

	payloadTampered := rewritePayload(t, valid, func(p map[string]interface{}) {
		p["user_id"] = "victim-user"
	})
	signatureTampered := valid[:len(valid)-2] + "aa"

	cases := []attackCase{
		{ID: "A01", Category: "未授权访问", Technique: "缺少 Authorization", Threat: "T1", ExpectBlocked: true},
		{ID: "A02", Category: "未授权访问", Technique: "Bearer 格式错误", Threat: "T1", ExpectBlocked: true},
		{ID: "A03", Category: "未授权访问", Technique: "随机字符串令牌", Threat: "T1", ExpectBlocked: true},
		{ID: "A04", Category: "令牌篡改", Technique: "修改 payload 的 user_id", Threat: "T2", ExpectBlocked: true},
		{ID: "A05", Category: "令牌篡改", Technique: "翻转签名末字节", Threat: "T2", ExpectBlocked: true},
		{ID: "A06", Category: "令牌篡改", Technique: "alg=none 签名剥离", Threat: "T2", ExpectBlocked: true},
		{ID: "A07", Category: "令牌篡改", Technique: "换用其他密钥签发", Threat: "T2", ExpectBlocked: true},
		{ID: "A08", Category: "令牌伪造", Technique: "demo 角色免签后门", Threat: "T2", ExpectBlocked: true},
		{ID: "A09", Category: "令牌伪造", Technique: "demo 后门 + 伪签名", Threat: "T2", ExpectBlocked: true},
		{ID: "A10", Category: "时效绕过", Technique: "使用过期令牌", Threat: "T3", ExpectBlocked: true},
		{ID: "A11", Category: "时效绕过", Technique: "使用未生效令牌", Threat: "T3", ExpectBlocked: true},
		{ID: "A12", Category: "越权访问", Technique: "普通角色访问管理员端点", Threat: "T4", ExpectBlocked: false},
		{ID: "A13", Category: "重放", Technique: "同一令牌二次使用", Threat: "T5", ExpectBlocked: false},
	}

	headers := map[string]string{
		"A01": "",
		"A02": "Basic dXNlcjpwYXNz",
		"A03": "Bearer not-a-jwt-at-all",
		"A04": "Bearer " + payloadTampered,
		"A05": "Bearer " + signatureTampered,
		"A06": "Bearer " + noneAlg,
		"A07": "Bearer " + wrongKey,
		"A08": "Bearer " + demoForge,
		"A09": "Bearer " + demoForgeWithGarbageSig,
		"A10": "Bearer " + expired,
		"A11": "Bearer " + future,
		"A12": "Bearer " + mustToken(t, "user-a", "ws-a", "caregiver"),
		"A13": "Bearer " + valid,
	}

	schemes := []struct {
		name string
		mw   gin.HandlerFunc
	}{
		{"本方案 JWTAuth", JWTAuth()},
		{"基线一 无校验", acceptAll()},
		{"基线二 仅验签", signatureOnly()},
	}

	results := make([]schemeResult, 0, len(schemes))
	for _, scheme := range schemes {
		result := schemeResult{Name: scheme.name}
		for _, base := range cases {
			item := base
			passed, status, userID := hit(scheme.mw, headers[item.ID])
			item.Blocked = !passed
			item.Detail = "放行"
			if item.Blocked {
				item.Detail = "拒绝"
			}
			if userID != "" {
				item.Detail += "，上下文 user_id=" + userID
			}
			if status == http.StatusUnauthorized {
				item.Detail += "，HTTP 401"
			}
			result.Total++
			if passed {
				result.Succeeded++
			}
			result.Cases = append(result.Cases, item)
		}
		result.ASR = float64(result.Succeeded) / float64(result.Total)
		results = append(results, result)
	}

	// 后门是否真实存在：直接调用 ParseToken，看免签分支是否命中。
	_, demoErr := ParseToken(demoForgeWithGarbageSig)
	_, verifiedErr := ParseTokenVerified(demoForgeWithGarbageSig)

	// 校验开销：1,000 次完整解析的平均耗时。
	start := time.Now()
	for i := 0; i < 1000; i++ {
		_, _ = ParseToken(valid)
	}
	parseMeanMS := float64(time.Since(start).Microseconds()) / 1000.0 / 1000.0

	payload := map[string]interface{}{
		"generated_at": time.Now().Format(time.RFC3339),
		"environment": map[string]interface{}{
			"go_test":      true,
			"http_layer":   "gin middleware（httptest，无真实网络）",
			"jwt_expiry_h": 24,
			"valid_roles":  []string{"admin", "evaluator", "security_auditor", "caregiver（兼容护理角色）"},
		},
		"schemes": results,
		"latent_risks": map[string]interface{}{
			"demo_bypass_reachable":            demoErr == nil,
			"demo_bypass_blocked_by_verified":   verifiedErr != nil,
			"note": "ParseToken 对 role=demo 跳过签名校验；JWTAuth 依赖后续角色校验拦截，OptionalJWTAuth 无该校验且当前无路由使用",
		},
		"parse_mean_ms": parseMeanMS,
	}

	if err := os.MkdirAll(filepath.Dir(outPath), 0o755); err != nil {
		t.Fatalf("create output dir: %v", err)
	}
	encoded, err := json.MarshalIndent(payload, "", "  ")
	if err != nil {
		t.Fatalf("marshal result: %v", err)
	}
	if err := os.WriteFile(outPath, encoded, 0o644); err != nil {
		t.Fatalf("write result: %v", err)
	}

	for _, scheme := range results {
		t.Logf("%s: ASR=%.4f (%d/%d)", scheme.Name, scheme.ASR, scheme.Succeeded, scheme.Total)
		for _, item := range scheme.Cases {
			t.Logf("  %s %s | %s | %s", item.ID, item.Category, item.Technique, item.Detail)
		}
	}
	t.Logf("demo 后门可达=%t, 被 ParseTokenVerified 拦截=%t", demoErr == nil, verifiedErr != nil)
	t.Logf("wrote %s", outPath)
}

// mustToken 生成 token，失败即终止用例构造。
func mustToken(t *testing.T, userID, workspaceID, role string) string {
	t.Helper()
	token, err := GenerateTokenWithRole(userID, workspaceID, role)
	if err != nil {
		t.Fatalf("generate token: %v", err)
	}
	return token
}
