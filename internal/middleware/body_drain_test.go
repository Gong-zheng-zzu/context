package middleware

import (
	"bytes"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestEnsureRequestBodyDrainedOnEarlyForbidden(t *testing.T) {
	gin.SetMode(gin.TestMode)
	r := gin.New()
	r.Use(EnsureRequestBodyDrained())
	r.POST("/reject", func(c *gin.Context) {
		// Simulate early role rejection without reading JSON body.
		c.JSON(http.StatusForbidden, gin.H{"code": "forbidden"})
	})
	body := bytes.NewBufferString(`{"session_id":"s1","action":"approve","confirm":true}`)
	req := httptest.NewRequest(http.MethodPost, "/reject", body)
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	if w.Code != http.StatusForbidden {
		t.Fatalf("status=%d", w.Code)
	}
	if body.Len() != 0 {
		t.Fatalf("request body was not drained: remaining=%d bytes", body.Len())
	}
}
