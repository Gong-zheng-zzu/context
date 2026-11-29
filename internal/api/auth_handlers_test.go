package api

import (
	"bytes"
	"encoding/json"
	"github.com/contextkeeper/service/internal/middleware"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestLoginHandlerRejectsMissingAuthConfig(t *testing.T) {
	t.Setenv("DEMO_AUTH_CREDENTIALS", "")
	t.Setenv("DEMO_AUTH_PASSWORD", "")

	gin.SetMode(gin.TestMode)
	recorder := httptest.NewRecorder()
	ctx, router := gin.CreateTestContext(recorder)
	router.POST("/login", LoginHandler)

	body, _ := json.Marshal(LoginRequest{
		UserID:   "doctor_001",
		Password: "secret",
	})

	req, _ := http.NewRequest(http.MethodPost, "/login", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	ctx.Request = req

	LoginHandler(ctx)

	if recorder.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected %d, got %d", http.StatusServiceUnavailable, recorder.Code)
	}
}

func TestLoginHandlerAcceptsConfiguredCredentials(t *testing.T) {
	t.Setenv("DEMO_AUTH_CREDENTIALS", "doctor_001:secret")
	t.Setenv("DEMO_AUTH_PASSWORD", "")
	t.Setenv("JWT_SECRET", "test-signing-secret")

	gin.SetMode(gin.TestMode)
	recorder := httptest.NewRecorder()
	ctx, _ := gin.CreateTestContext(recorder)

	body, _ := json.Marshal(LoginRequest{
		UserID:      "doctor_001",
		Password:    "secret",
		WorkspaceID: "ws-1",
	})

	req, _ := http.NewRequest(http.MethodPost, "/login", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	ctx.Request = req

	LoginHandler(ctx)

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected %d, got %d", http.StatusOK, recorder.Code)
	}
	var response struct {
		Data LoginResponse `json:"data"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &response); err != nil {
		t.Fatal(err)
	}
	claims, err := middleware.ParseTokenVerified(response.Data.Token)
	if err != nil || claims.WorkspaceID == "ws-1" || claims.WorkspaceID != "workspace-doctor_001" || claims.TenantID != "tenant-doctor_001" {
		t.Fatalf("client minted workspace authority: %#v %v", claims, err)
	}
}
