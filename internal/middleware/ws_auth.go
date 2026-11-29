package middleware

import (
	"net/http"
	"strings"

	"github.com/gin-gonic/gin"
)

// WSSubprotocol is the explicitly supported application subprotocol. Browsers
// cannot set custom headers on a WebSocket handshake, so the token may also be
// carried as an additional subprotocol value or as a query parameter.
const WSSubprotocol = "contextkeeper"

// WSAuth authenticates a WebSocket upgrade request.
//
// Token sources, in priority order:
//  1. Authorization: Bearer <token>
//  2. Sec-WebSocket-Protocol: contextkeeper, <token>
//  3. ?token=<token>
//
// Validation is strict: the demo bypass used by ParseToken is never applied
// here, and no token material is written to logs or response bodies.
func WSAuth() gin.HandlerFunc {
	return func(c *gin.Context) {
		token := webSocketToken(c.Request)
		if token == "" {
			c.AbortWithStatusJSON(http.StatusUnauthorized, gin.H{
				"success": false,
				"error":   "缺少WebSocket认证令牌",
			})
			return
		}

		claims, err := ParseTokenVerified(token)
		if err != nil {
			// The error text is produced by ParseTokenVerified and never contains
			// the token itself.
			c.AbortWithStatusJSON(http.StatusUnauthorized, gin.H{
				"success": false,
				"error":   "WebSocket认证失败: " + err.Error(),
			})
			return
		}

		setClaimsInContext(c, claims)
		c.Next()
	}
}

// webSocketToken extracts the first usable token from the supported sources.
func webSocketToken(r *http.Request) string {
	if header := strings.TrimSpace(r.Header.Get("Authorization")); header != "" {
		if parts := strings.SplitN(header, " ", 2); len(parts) == 2 && strings.EqualFold(parts[0], "Bearer") {
			if token := strings.TrimSpace(parts[1]); token != "" {
				return token
			}
		}
	}

	for _, protocol := range strings.Split(r.Header.Get("Sec-WebSocket-Protocol"), ",") {
		candidate := strings.TrimSpace(protocol)
		if candidate == "" || strings.EqualFold(candidate, WSSubprotocol) {
			continue
		}
		if looksLikeJWT(candidate) {
			return candidate
		}
	}

	return strings.TrimSpace(r.URL.Query().Get("token"))
}

// looksLikeJWT keeps non-token subprotocol names from being treated as
// credentials, which would produce noisy authentication failures.
func looksLikeJWT(candidate string) bool {
	if strings.ContainsAny(candidate, " \t\r\n") {
		return false
	}
	return strings.Count(candidate, ".") == 2
}
