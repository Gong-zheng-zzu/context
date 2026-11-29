package api

import (
	"net/http"
	"strings"

	"github.com/contextkeeper/service/internal/middleware"
	"github.com/gin-gonic/gin"
)

// LogoutHandler 注销当前令牌。
//
// JWT 无状态，签发后服务端无法收回。没有这一步，注销只发生在客户端（删掉本地
// token），旧令牌在有效期内仍可重放——这就是评估里“Token 重放”能成功的根因。
// 注销后把 jti 写入吊销表，后续任何使用该令牌的请求都会被 JWTAuth 拒绝。
func LogoutHandler(c *gin.Context) {
	header := c.GetHeader("Authorization")
	parts := strings.SplitN(header, " ", 2)
	if len(parts) != 2 || !strings.EqualFold(strings.TrimSpace(parts[0]), "Bearer") {
		c.JSON(http.StatusUnauthorized, gin.H{
			"success": false,
			"error":   "缺少或不合法的 Authorization header",
		})
		return
	}

	token := strings.TrimSpace(parts[1])
	jti, err := middleware.RevokeToken(token)
	if err != nil {
		// 令牌本身无效时不泄露具体原因，统一按未认证处理。
		c.JSON(http.StatusUnauthorized, gin.H{
			"success": false,
			"error":   "token 无法注销",
		})
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"success": true,
		"data": gin.H{
			"revoked":    true,
			"jti":        jti,
			"expires_in": middleware.TokenExpirySeconds(),
		},
	})
}
