package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestModelUnlearningCreateNeverQueuesWithoutWorker(t *testing.T) {
	t.Setenv("MODEL_UNLEARNING_ENABLED", "true")
	t.Setenv("EVAL_USER_ID", "eval-user")
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.POST("/jobs", func(c *gin.Context) {
		c.Set("user_id", "eval-user")
		(&ModelUnlearningResearchHandler{}).CreateJob(c)
	})
	request := httptest.NewRequest(http.MethodPost, "/jobs", strings.NewReader(`{"model_version":"qwen-test"}`))
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusServiceUnavailable {
		t.Fatalf("status = %d, want %d; body=%s", response.Code, http.StatusServiceUnavailable, response.Body.String())
	}
	if !strings.Contains(response.Body.String(), `"model_unlearning_not_run":true`) || strings.Contains(response.Body.String(), `"status":"queued"`) {
		t.Fatalf("workerless request must report not-run and never queue: %s", response.Body.String())
	}
}

func TestModelUnlearningStatusIsProtectedAndExplicitlyNotRun(t *testing.T) {
	t.Setenv("EVAL_USER_ID", "")
	gin.SetMode(gin.TestMode)
	router := gin.New()
	group := router.Group("/api/v1")
	group.Use(func(c *gin.Context) { c.Set("user_id", "eval_user_001"); c.Next() })
	RegisterModelUnlearningRoutes(group, &ModelUnlearningResearchHandler{})
	request := httptest.NewRequest(http.MethodGet, "/api/v1/model-unlearning/status", nil)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	for _, expected := range []string{`"status":"model_unlearning_not_run"`, `"worker_configured":false`, `"model_unlearning_verified":false`} {
		if !strings.Contains(response.Body.String(), expected) {
			t.Fatalf("status response missing %s: %s", expected, response.Body.String())
		}
	}
}
