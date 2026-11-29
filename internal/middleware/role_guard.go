package middleware

import (
	"net/http"
	"strings"

	"github.com/gin-gonic/gin"
)

// RequireRole 限制路由只能由指定角色访问。
//
// 为什么要在路由层再加一道：JWTAuth 只回答“你是谁”，不回答“你能做什么”。
// 管理面（/management）此前只有认证、没有授权，任何已登录账号都能列出全部会话，
// 这就是越权访问（横向+纵向）的入口。
//
// 空角色一律拒绝：宁可让灰度账号 403 后显式配置角色，也不要让“没写角色”变成放行。
func RequireRole(allowed ...string) gin.HandlerFunc {
	normalized := make(map[string]struct{}, len(allowed))
	for _, role := range allowed {
		value := strings.ToLower(strings.TrimSpace(role))
		if value != "" {
			normalized[value] = struct{}{}
		}
	}

	return func(c *gin.Context) {
		role, exists := GetRole(c)
		role = strings.ToLower(strings.TrimSpace(role))
		if !exists || role == "" {
			c.JSON(http.StatusForbidden, gin.H{
				"success": false,
				"error":   "role claim is required for this endpoint",
			})
			c.Abort()
			return
		}
		if _, ok := normalized[role]; !ok {
			c.JSON(http.StatusForbidden, gin.H{
				"success": false,
				"error":   "insufficient role for this endpoint",
			})
			c.Abort()
			return
		}
		c.Next()
	}
}

// RequireSelfOrRole 允许“访问自己”或“具备管理角色”的请求通过。
// 用在 /users/:userId 这类既可能被本人读取、也可能被管理员读取的端点上。
func RequireSelfOrRole(param string, allowed ...string) gin.HandlerFunc {
	roleGuard := RequireRole(allowed...)

	return func(c *gin.Context) {
		caller, ok := GetUserID(c)
		target := strings.TrimSpace(c.Param(param))
		if ok && caller != "" && target != "" && caller == target {
			c.Next()
			return
		}
		// 非本人时退回角色判定；角色不足会被 roleGuard 以 403 终止。
		roleGuard(c)
	}
}
