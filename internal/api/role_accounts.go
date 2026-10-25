package api

import (
	"net/http"

	"github.com/contextkeeper/service/internal/auth"
	"github.com/gin-gonic/gin"
)

func RoleDemoAccountsHandler(c *gin.Context) {
	c.Header("Cache-Control", "no-store")
	role := c.Query("role")
	switch auth.Role(role) {
	case auth.LegacyRoleCaregiver, auth.LegacyRoleDoctor, auth.LegacyRoleFamily, auth.LegacyRoleElder:
	default:
		c.JSON(http.StatusBadRequest, APIResponse{Success: false, Error: "unsupported demo role"})
		return
	}
	c.JSON(http.StatusOK, APIResponse{Success: true, Data: gin.H{
		"role": role, "user_ids": auth.AvailableDemoRoleUsers(role),
	}})
}
