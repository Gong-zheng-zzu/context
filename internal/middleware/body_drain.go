package middleware

import (
	"io"

	"github.com/gin-gonic/gin"
)

// EnsureRequestBodyDrained drains up to 1 MiB of unread request body after downstream
// handlers return (before net/http flushes the response and closes the connection).
// Early 4xx/5xx rejections that never bind JSON otherwise leave unread bytes on the
// socket, which on Windows triggers TCP RST and surfaces to clients as WinError 10054
// instead of the JSON error response. Successful JSON handlers already consumed the
// body, making this a zero-read no-op for them.
func EnsureRequestBodyDrained() gin.HandlerFunc {
	return func(c *gin.Context) {
		defer func() {
			if c.Request != nil && c.Request.Body != nil {
				_, _ = io.Copy(io.Discard, io.LimitReader(c.Request.Body, 1<<20))
			}
		}()
		c.Next()
	}
}
