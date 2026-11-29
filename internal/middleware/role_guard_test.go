package middleware

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
)

func roleContextRequest(role, userID, target string) (*gin.Context, *httptest.ResponseRecorder) {
	gin.SetMode(gin.TestMode)
	recorder := httptest.NewRecorder()
	context, _ := gin.CreateTestContext(recorder)
	context.Request = httptest.NewRequest(http.MethodGet, "/management/sessions", nil)
	context.Set("role", role)
	context.Set("user_id", userID)
	if target != "" {
		context.Params = gin.Params{{Key: "userId", Value: target}}
	}
	return context, recorder
}

func TestRequireRoleBlocksCaregiverOnManagementRoute(t *testing.T) {
	context, recorder := roleContextRequest("caregiver", "nurse_1", "")
	RequireRole("admin", "security_auditor")(context)

	if recorder.Code != http.StatusForbidden {
		t.Fatalf("护工访问管理面应 403，实际 %d", recorder.Code)
	}
	if !context.IsAborted() {
		t.Fatal("拒绝后必须 Abort，否则后续处理器仍会执行")
	}
}

func TestRequireRoleAllowsAdmin(t *testing.T) {
	context, recorder := roleContextRequest("admin", "admin_1", "")
	RequireRole("admin", "security_auditor")(context)

	if recorder.Code == http.StatusForbidden {
		t.Fatalf("管理员不应被拒绝，body=%s", recorder.Body.String())
	}
	if context.IsAborted() {
		t.Fatal("管理员通过后不应 Abort")
	}
}

func TestRequireRoleRejectsEmptyRole(t *testing.T) {
	context, recorder := roleContextRequest("", "anonymous_role", "")
	RequireRole("admin")(context)

	if recorder.Code != http.StatusForbidden {
		t.Fatalf("空角色应 403，实际 %d", recorder.Code)
	}
}

func TestRequireSelfOrRoleAllowsSelf(t *testing.T) {
	context, recorder := roleContextRequest("caregiver", "nurse_1", "nurse_1")
	RequireSelfOrRole("userId", "admin")(context)

	if recorder.Code == http.StatusForbidden || context.IsAborted() {
		t.Fatalf("本人访问自己的资源不应被拒绝，body=%s", recorder.Body.String())
	}
}

func TestRequireSelfOrRoleBlocksOtherUser(t *testing.T) {
	context, recorder := roleContextRequest("caregiver", "nurse_1", "nurse_2")
	RequireSelfOrRole("userId", "admin")(context)

	if recorder.Code != http.StatusForbidden {
		t.Fatalf("跨用户访问应 403，实际 %d", recorder.Code)
	}
}
