package contract

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/contextkeeper/service/internal/api"
	"github.com/contextkeeper/service/internal/middleware"
	"github.com/gin-gonic/gin"
)

// 本文件是前端调用面与后端路由注册之间的契约测试。
//
// 路径清单来自前端审计结论（扩展 + 审计页 + 配置页 + 演示页实际调用的端点），
// 目的是在没有真实依赖的情况下发现两类回归：
//  1. 公开端点被误删或改名（前端会得到 404）。
//  2. 受保护端点漏挂 JWT/WSAuth 中间件（匿名请求不再返回 401）。

// publicRoutes 必须能被路由到；用空 body 请求时允许 400/401/503，但不能是 404。
var publicRoutes = []struct {
	method string
	path   string
}{
	{http.MethodPost, "/api/auth/login"},
	{http.MethodPost, "/api/role/login"},
}

// protectedRoutes 全部要求 Bearer 认证，匿名请求必须是 401。
var protectedRoutes = []struct {
	method string
	path   string
}{
	{http.MethodGet, "/ws"},
	{http.MethodGet, "/ws/status"},
	{http.MethodGet, "/ws/debug"},
	{http.MethodPost, "/api/ws/register-session"},
	{http.MethodPost, "/api/users"},
	{http.MethodPut, "/api/users/user_contract"},
	{http.MethodGet, "/api/users/user_contract"},
	{http.MethodGet, "/management/sessions"},
	{http.MethodGet, "/management/users/user_contract/sessions"},
	{http.MethodDelete, "/api/sessions/session-contract"},
	{http.MethodGet, "/api/v1/audit/verify"},
	{http.MethodGet, "/api/v1/audit/traces/trace-contract"},
	{http.MethodPost, "/api/v1/evidence/episodes"},
	{http.MethodPost, "/api/v1/evidence/entities"},
	{http.MethodPost, "/api/v1/evidence/edges"},
	{http.MethodGet, "/api/v1/evidence/graph"},
	{http.MethodPost, "/api/v1/memory/ingest"},
	{http.MethodPost, "/api/v1/memory/retrieve"},
	{http.MethodPost, "/api/v1/multimodal/image/deidentify"},
	{http.MethodPost, "/api/v1/multimodal/audio/privacy-analysis"},
}

// contractRouter mirrors the production mounting of the audited routes. It uses a
// zero-value handler: anonymous requests are rejected by middleware before any
// handler runs, so no service dependencies are required.
func contractRouter(t *testing.T) *gin.Engine {
	t.Helper()
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.Use(gin.Recovery())

	router.POST("/api/auth/login", api.LoginHandler)
	router.POST("/api/role/login", api.RoleLoginHandler)

	handler := &api.Handler{}

	protected := router.Group("/api")
	protected.Use(middleware.JWTAuth())
	handler.RegisterCompetitionCapabilityRoutes(protected)
	handler.RegisterAuditTraceRoutes(protected)
	handler.RegisterMemorySecurityRoutes(protected)
	handler.RegisterCompetitionMultimodalRoutes(protected)

	handler.RegisterWebSocketRoutes(router)
	handler.RegisterManagementRoutes(router)
	return router
}

// routeRegistered reports whether method+path matches a registered route
// pattern, treating ":param" segments as wildcards.
func routeRegistered(routes gin.RoutesInfo, method, requestPath string) bool {
	pathParts := strings.Split(strings.Trim(requestPath, "/"), "/")
	for _, route := range routes {
		if route.Method != method {
			continue
		}
		patternParts := strings.Split(strings.Trim(route.Path, "/"), "/")
		if len(patternParts) != len(pathParts) {
			continue
		}
		matched := true
		for index, part := range patternParts {
			if strings.HasPrefix(part, ":") || strings.HasPrefix(part, "*") {
				continue
			}
			if part != pathParts[index] {
				matched = false
				break
			}
		}
		if matched {
			return true
		}
	}
	return false
}

func TestPublicFrontendRoutesAreRegistered(t *testing.T) {
	router := contractRouter(t)
	routes := router.Routes()

	for _, route := range publicRoutes {
		key := route.method + " " + route.path
		if !routeRegistered(routes, route.method, route.path) {
			t.Errorf("public route %s is not registered", key)
			continue
		}

		request := httptest.NewRequest(route.method, route.path, strings.NewReader(`{}`))
		request.Header.Set("Content-Type", "application/json")
		response := httptest.NewRecorder()
		router.ServeHTTP(response, request)
		if response.Code == http.StatusNotFound {
			t.Errorf("public route %s returned 404", key)
		}
	}
}

func TestProtectedFrontendRoutesRequireAuthentication(t *testing.T) {
	router := contractRouter(t)
	routes := router.Routes()

	for _, route := range protectedRoutes {
		key := route.method + " " + route.path
		if !routeRegistered(routes, route.method, route.path) {
			t.Errorf("protected route %s is not registered", key)
			continue
		}

		request := httptest.NewRequest(route.method, route.path, strings.NewReader(`{}`))
		request.Header.Set("Content-Type", "application/json")
		response := httptest.NewRecorder()
		router.ServeHTTP(response, request)

		if response.Code != http.StatusUnauthorized {
			t.Errorf("protected route %s status = %d, want 401", key, response.Code)
		}
	}
}

func TestWebSocketRouteRejectsAnonymousUpgradeWith401(t *testing.T) {
	router := contractRouter(t)

	request := httptest.NewRequest(http.MethodGet, "/ws?userId=user_contract", nil)
	request.Header.Set("Connection", "Upgrade")
	request.Header.Set("Upgrade", "websocket")
	request.Header.Set("Sec-WebSocket-Version", "13")
	request.Header.Set("Sec-WebSocket-Key", "dGhlIHNhbXBsZSBub25jZQ==")
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)

	if response.Code != http.StatusUnauthorized {
		t.Fatalf("anonymous /ws status = %d, want 401", response.Code)
	}
	if strings.Contains(response.Body.String(), "token") {
		t.Fatalf("anonymous /ws response must not echo token material: %s", response.Body.String())
	}
}
