package middleware

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/auth"
	"github.com/gin-gonic/gin"
	"github.com/golang-jwt/jwt/v5"
)

// JWT配置
var (
	jwtExpiry = 24 * time.Hour // Token有效期24小时
)

// jwtSigningKey resolves the secret at signing and validation time. This keeps
// the process configuration authoritative and makes credential configuration
// testable without relying on package initialization order.
func jwtSigningKey() []byte {
	return []byte(getEnvOrDefault("JWT_SECRET", ""))
}

// Claims JWT声明
type Claims struct {
	UserID      string `json:"user_id"`
	TenantID    string `json:"tenant_id,omitempty"`
	WorkspaceID string `json:"workspace_id,omitempty"`
	Role        string `json:"role,omitempty"` // 用户角色：caregiver/doctor/family/elder
	jwt.RegisteredClaims
}

// newTokenID 生成不可预测的令牌标识（jti）。
// 失败时退回时间戳，保证签发不因熵源异常而中断。
func newTokenID() string {
	buffer := make([]byte, 16)
	if _, err := rand.Read(buffer); err != nil {
		return fmt.Sprintf("%d", time.Now().UnixNano())
	}
	return hex.EncodeToString(buffer)
}

// GenerateToken 生成JWT Token
func GenerateToken(userID, workspaceID string) (string, error) {
	return GenerateTokenWithRole(userID, workspaceID, "")
}

// GenerateTokenWithRole 生成带角色的JWT Token
func GenerateTokenWithRole(userID, workspaceID, role string) (string, error) {
	return generateTokenWithScope(userID, "", workspaceID, role)
}

// GenerateIdentityToken resolves membership from server configuration. Use at
// credential-based login boundaries instead of accepting a workspace claim.
func GenerateIdentityToken(userID, role string) (string, error) {
	scope, err := auth.ResolveIdentityScope(userID)
	if err != nil {
		return "", err
	}
	return generateTokenWithScope(userID, scope.TenantID, scope.WorkspaceID, role)
}

func generateTokenWithScope(userID, tenantID, workspaceID, role string) (string, error) {
	jwtSecret := jwtSigningKey()
	if len(jwtSecret) == 0 {
		return "", fmt.Errorf("JWT_SECRET is not configured")
	}

	claims := Claims{
		UserID:      userID,
		TenantID:    tenantID,
		WorkspaceID: workspaceID,
		Role:        role,
		RegisteredClaims: jwt.RegisteredClaims{
			ExpiresAt: jwt.NewNumericDate(time.Now().Add(jwtExpiry)),
			IssuedAt:  jwt.NewNumericDate(time.Now()),
			NotBefore: jwt.NewNumericDate(time.Now()),
			// Include a per-token identifier so two tokens minted in the same
			// second are still distinct and independently revocable/auditable.
			//
			// 用随机值而不是时间戳：Windows 上 time.Now().UnixNano() 的分辨率
			// 只有百纳秒级，连续两次签发可能拿到同一个值；jti 一旦重复，吊销
			// 其中一枚会连带作废另一台设备上的会话。
			ID:     newTokenID(),
			Issuer: "context-keeper",
		},
	}

	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	return token.SignedString(jwtSecret)
}

// ParseToken 解析JWT Token
//
// 早期实现有一条“role=demo 免签”分支：只要 payload 里写 demo 就跳过签名校验。
// 它等价于把 /api 的认证交给请求方自己声明，任何人自签一个 demo 令牌即可读写
// 任意用户的数据，属于认证后门而非兼容性开关，已移除。
// 演示角色现在同样必须使用服务端签发的令牌，仅在角色校验阶段被允许放行。
func ParseToken(tokenString string) (*Claims, error) {
	return parseTokenWithSignature(tokenString)
}

// ParseTokenVerified performs the full signature, expiry and role validation
// without the demo bypass. It never echoes the token material in errors so the
// result is safe to surface in logs and HTTP responses.
func ParseTokenVerified(tokenString string) (*Claims, error) {
	claims, err := parseTokenWithSignature(strings.TrimSpace(tokenString))
	if err != nil {
		return nil, err
	}
	if claims.Role == "demo" {
		return nil, fmt.Errorf("demo tokens are not accepted on this endpoint")
	}
	if claims.Role != "" && !auth.IsValidRole(claims.Role) {
		return nil, fmt.Errorf("invalid role claim")
	}
	if strings.TrimSpace(claims.UserID) == "" {
		return nil, fmt.Errorf("token is missing user identity")
	}
	return claims, nil
}

// parseTokenWithSignature verifies the HMAC signature and registered claims.
func parseTokenWithSignature(tokenString string) (*Claims, error) {
	if strings.TrimSpace(tokenString) == "" {
		return nil, fmt.Errorf("empty token")
	}

	jwtSecret := jwtSigningKey()
	if len(jwtSecret) == 0 {
		return nil, fmt.Errorf("JWT_SECRET is not configured")
	}

	token, err := jwt.ParseWithClaims(tokenString, &Claims{}, func(token *jwt.Token) (interface{}, error) {
		// 验证签名方法
		if _, ok := token.Method.(*jwt.SigningMethodHMAC); !ok {
			return nil, fmt.Errorf("unexpected signing method: %v", token.Header["alg"])
		}
		return jwtSecret, nil
	}, jwt.WithValidMethods([]string{jwt.SigningMethodHS256.Alg()}))

	if err != nil {
		return nil, err
	}

	if claims, ok := token.Claims.(*Claims); ok && token.Valid {
		return claims, nil
	}

	return nil, fmt.Errorf("invalid token")
}

// setClaimsInContext publishes the verified identity to the gin context using
// the same keys as JWTAuth so downstream handlers stay protocol agnostic.
func setClaimsInContext(c *gin.Context, claims *Claims) {
	c.Set("user_id", claims.UserID)
	tenantID := claims.TenantID
	if tenantID == "" {
		tenantID = claims.WorkspaceID
	}
	c.Set("tenant_id", tenantID)
	c.Set("workspace_id", claims.WorkspaceID)
	c.Set("role", claims.Role)
}

// JWTAuth JWT认证中间件
func JWTAuth() gin.HandlerFunc {
	return func(c *gin.Context) {
		// 从Header获取Token
		authHeader := c.GetHeader("Authorization")
		if authHeader == "" {
			c.JSON(http.StatusUnauthorized, gin.H{
				"success": false,
				"error":   "缺少Authorization header",
			})
			c.Abort()
			return
		}

		// 验证Bearer格式
		parts := strings.SplitN(authHeader, " ", 2)
		if len(parts) != 2 || parts[0] != "Bearer" {
			c.JSON(http.StatusUnauthorized, gin.H{
				"success": false,
				"error":   "Authorization格式错误，应为: Bearer {token}",
			})
			c.Abort()
			return
		}

		tokenString := parts[1]

		// 解析Token
		claims, err := ParseToken(tokenString)
		if err != nil {
			c.JSON(http.StatusUnauthorized, gin.H{
				"success": false,
				"error":   fmt.Sprintf("Token验证失败: %v", err),
			})
			c.Abort()
			return
		}
		if claims.Role != "" && !auth.IsValidRole(claims.Role) {
			c.JSON(http.StatusUnauthorized, gin.H{
				"success": false,
				"error":   "invalid role claim",
			})
			c.Abort()
			return
		}
		// 注销或判定泄露后，令牌会被登记到吊销表；此处拒绝其任何后续使用。
		if IsRevoked(claims.ID) {
			c.JSON(http.StatusUnauthorized, gin.H{
				"success": false,
				"error":   "token has been revoked",
			})
			c.Abort()
			return
		}

		// 将用户信息存入上下文
		setClaimsInContext(c, claims)

		c.Next()
	}
}

// OptionalJWTAuth 可选JWT认证（用于兼容旧接口）
func OptionalJWTAuth() gin.HandlerFunc {
	return func(c *gin.Context) {
		authHeader := c.GetHeader("Authorization")
		if authHeader != "" {
			parts := strings.SplitN(authHeader, " ", 2)
			if len(parts) == 2 && parts[0] == "Bearer" {
				claims, err := ParseToken(parts[1])
				if err == nil {
					c.Set("user_id", claims.UserID)
					c.Set("workspace_id", claims.WorkspaceID)
				}
			}
		}
		c.Next()
	}
}

// GetUserID 从上下文获取用户ID
func GetUserID(c *gin.Context) (string, bool) {
	userID, exists := c.Get("user_id")
	if !exists {
		return "", false
	}
	return userID.(string), true
}

// GetWorkspaceID 从上下文获取工作空间ID
func GetWorkspaceID(c *gin.Context) (string, bool) {
	workspaceID, exists := c.Get("workspace_id")
	if !exists {
		return "", false
	}
	return workspaceID.(string), true
}

// GetTenantID returns the server-derived tenant scope. Older tokens do not
// carry tenant_id, so workspace_id is the compatibility fallback.
func GetTenantID(c *gin.Context) (string, bool) {
	tenantID, exists := c.Get("tenant_id")
	if !exists {
		return GetWorkspaceID(c)
	}
	value, ok := tenantID.(string)
	return value, ok && strings.TrimSpace(value) != ""
}

// GetRole 从上下文获取用户角色
func GetRole(c *gin.Context) (string, bool) {
	role, exists := c.Get("role")
	if !exists {
		return "", false
	}
	return role.(string), true
}

// getEnvOrDefault 获取环境变量或默认值
func getEnvOrDefault(key, defaultValue string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return defaultValue
}
