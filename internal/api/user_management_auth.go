package api

import (
	"net/http"
	"strings"

	"github.com/contextkeeper/service/internal/middleware"
	"github.com/gin-gonic/gin"
)

// authorizeUserManagement protects the user-management endpoints from being
// used as a cross-tenant profile or account administration API. Doctors and
// admins may manage any user; every authenticated role may read and write its
// own profile so the desktop extension can self-enroll without an admin.
func authorizeUserManagement(c *gin.Context, targetUserID, operation string) bool {
	requester := authenticatedUserID(c)
	if requester == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"success": false, "error": "authenticated user is required"})
		return false
	}
	role, _ := middleware.GetRole(c)
	privileged := role == "doctor" || role == "admin"
	allowed := false
	switch strings.ToLower(operation) {
	case "read", "write", "create":
		allowed = privileged || requester == targetUserID
	}
	if !allowed {
		c.JSON(http.StatusForbidden, gin.H{"success": false, "error": "user management access is not permitted"})
		return false
	}
	return true
}
