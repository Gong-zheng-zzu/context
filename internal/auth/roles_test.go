package auth

import (
	"testing"
)

func TestIsValidRole(t *testing.T) {
	tests := []struct {
		name     string
		role     string
		expected bool
	}{
		// 标准评测角色
		{"admin role", "admin", true},
		{"evaluator role", "evaluator", true},
		{"security_auditor role", "security_auditor", true},

		// 旧别名
		{"deprecated evaluation role", "evaluation", true},

		// 废弃的护理角色（仍然有效，但无评测权限）
		{"legacy caregiver role", "caregiver", true},
		{"legacy doctor role", "doctor", true},
		{"legacy family role", "family", true},
		{"legacy elder role", "elder", true},

		// 无效角色
		{"invalid role", "invalid", false},
		{"empty role", "", false},
		{"unknown role", "nurse", false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			result := IsValidRole(tt.role)
			if result != tt.expected {
				t.Errorf("IsValidRole(%q) = %v, want %v", tt.role, result, tt.expected)
			}
		})
	}
}

func TestIsEvaluationRole(t *testing.T) {
	tests := []struct {
		name     string
		role     string
		canEval  bool
	}{
		// 有评测权限的角色
		{"admin has evaluation", "admin", true},
		{"evaluator has evaluation", "evaluator", true},
		{"security_auditor has evaluation", "security_auditor", true},
		{"deprecated evaluation has evaluation", "evaluation", true},

		// 无评测权限的角色
		{"caregiver no evaluation", "caregiver", false},
		{"doctor no evaluation", "doctor", false},
		{"family no evaluation", "family", false},
		{"elder no evaluation", "elder", false},

		// 无效角色
		{"invalid role no evaluation", "invalid", false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			result := IsEvaluationRole(tt.role)
			if result != tt.canEval {
				t.Errorf("IsEvaluationRole(%q) = %v, want %v", tt.role, result, tt.canEval)
			}
		})
	}
}

func TestIsAuditRole(t *testing.T) {
	tests := []struct {
		name     string
		role     string
		canAudit bool
	}{
		// 有审计权限的角色
		{"admin has audit", "admin", true},
		{"evaluator has audit", "evaluator", true},
		{"security_auditor has audit", "security_auditor", true},
		{"deprecated evaluation has audit", "evaluation", true},

		// 无审计权限的角色
		{"caregiver no audit", "caregiver", false},
		{"doctor no audit", "doctor", false},
		{"family no audit", "family", false},
		{"elder no audit", "elder", false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			result := IsAuditRole(tt.role)
			if result != tt.canAudit {
				t.Errorf("IsAuditRole(%q) = %v, want %v", tt.role, result, tt.canAudit)
			}
		})
	}
}

func TestGetPermission(t *testing.T) {
	tests := []struct {
		name          string
		role          Role
		expectError   bool
		checkEval     bool
		expectEval    bool
	}{
		{
			name:        "admin permissions",
			role:        RoleAdmin,
			expectError: false,
			checkEval:   true,
			expectEval:  true,
		},
		{
			name:        "evaluator permissions",
			role:        RoleEvaluator,
			expectError: false,
			checkEval:   true,
			expectEval:  true,
		},
		{
			name:        "security_auditor permissions",
			role:        RoleSecurityAuditor,
			expectError: false,
			checkEval:   true,
			expectEval:  true,
		},
		{
			name:        "caregiver no eval permission",
			role:        LegacyRoleCaregiver,
			expectError: false,
			checkEval:   true,
			expectEval:  false,
		},
		{
			name:        "doctor no eval permission",
			role:        LegacyRoleDoctor,
			expectError: false,
			checkEval:   true,
			expectEval:  false,
		},
		{
			name:        "invalid role",
			role:        Role("invalid"),
			expectError: true,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			perm, err := GetPermission(tt.role)

			if tt.expectError {
				if err == nil {
					t.Errorf("GetPermission(%q) expected error, got nil", tt.role)
				}
				return
			}

			if err != nil {
				t.Errorf("GetPermission(%q) unexpected error: %v", tt.role, err)
				return
			}

			if tt.checkEval && perm.CanAccessEvaluation != tt.expectEval {
				t.Errorf("GetPermission(%q).CanAccessEvaluation = %v, want %v",
					tt.role, perm.CanAccessEvaluation, tt.expectEval)
			}
		})
	}
}

func TestRolePermissionConsistency(t *testing.T) {
	// 测试角色权限的一致性

	// 所有评测角色都应该有审计权限
	evalRoles := []Role{RoleAdmin, RoleEvaluator, RoleSecurityAuditor, DeprecatedRoleEvaluation}
	for _, role := range evalRoles {
		perm, err := GetPermission(role)
		if err != nil {
			t.Errorf("GetPermission(%q) error: %v", role, err)
			continue
		}

		if !perm.CanAccessEvaluation {
			t.Errorf("Evaluation role %q should have CanAccessEvaluation", role)
		}

		if !perm.CanAccessAuditLog {
			t.Errorf("Evaluation role %q should have CanAccessAuditLog", role)
		}

		if !perm.CanVerifyAuditChain {
			t.Errorf("Evaluation role %q should have CanVerifyAuditChain", role)
		}
	}

	// 所有护理角色都不应该有评测权限
	legacyRoles := []Role{LegacyRoleCaregiver, LegacyRoleDoctor, LegacyRoleFamily, LegacyRoleElder}
	for _, role := range legacyRoles {
		perm, err := GetPermission(role)
		if err != nil {
			t.Errorf("GetPermission(%q) error: %v", role, err)
			continue
		}

		if perm.CanAccessEvaluation {
			t.Errorf("Legacy role %q should NOT have CanAccessEvaluation", role)
		}

		if perm.CanAccessAuditLog {
			t.Errorf("Legacy role %q should NOT have CanAccessAuditLog", role)
		}

		if perm.CanVerifyAuditChain {
			t.Errorf("Legacy role %q should NOT have CanVerifyAuditChain", role)
		}
	}
}

func TestCanAccessElder(t *testing.T) {
	// 初始化测试数据
	InitDemoRelations()

	tests := []struct {
		name     string
		userID   string
		role     Role
		elderID  string
		expected bool
	}{
		// 医生可以访问所有老人
		{"doctor can access elder_001", "doctor_001", LegacyRoleDoctor, "elder_001", true},
		{"doctor can access elder_002", "doctor_001", LegacyRoleDoctor, "elder_002", true},
		{"doctor can access elder_003", "doctor_001", LegacyRoleDoctor, "elder_003", true},

		// 护工只能访问关联的老人
		{"caregiver can access assigned elder_001", "caregiver_001", LegacyRoleCaregiver, "elder_001", true},
		{"caregiver can access assigned elder_002", "caregiver_001", LegacyRoleCaregiver, "elder_002", true},
		{"caregiver cannot access unassigned elder_003", "caregiver_001", LegacyRoleCaregiver, "elder_003", false},

		// 家属只能访问自己的亲属
		{"family can access own elder", "family_001", LegacyRoleFamily, "elder_001", true},
		{"family cannot access other elder", "family_001", LegacyRoleFamily, "elder_002", false},

		// 老人只能访问自己
		{"elder can access self", "elder_001", LegacyRoleElder, "elder_001", true},
		{"elder cannot access other", "elder_001", LegacyRoleElder, "elder_002", false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			result := CanAccessElder(tt.userID, tt.role, tt.elderID)
			if result != tt.expected {
				t.Errorf("CanAccessElder(%q, %q, %q) = %v, want %v",
					tt.userID, tt.role, tt.elderID, result, tt.expected)
			}
		})
	}
}

func TestGetRoleName(t *testing.T) {
	tests := []struct {
		role     Role
		expected string
	}{
		{RoleAdmin, "管理员"},
		{RoleEvaluator, "评测者"},
		{RoleSecurityAuditor, "安全审计员"},
		{LegacyRoleCaregiver, "护工"},
		{LegacyRoleDoctor, "医生"},
		{LegacyRoleFamily, "家属"},
		{LegacyRoleElder, "老人"},
	}

	for _, tt := range tests {
		t.Run(string(tt.role), func(t *testing.T) {
			result := GetRoleName(tt.role)
			if result != tt.expected {
				t.Errorf("GetRoleName(%q) = %q, want %q", tt.role, result, tt.expected)
			}
		})
	}
}

func TestBackwardCompatibility(t *testing.T) {
	// 测试向后兼容性：旧的 "evaluation" 别名应该映射到评测权限
	t.Run("evaluation alias works", func(t *testing.T) {
		if !IsValidRole("evaluation") {
			t.Error("evaluation role should be valid")
		}

		if !IsEvaluationRole("evaluation") {
			t.Error("evaluation role should have evaluation permission")
		}

		perm, err := GetPermission(DeprecatedRoleEvaluation)
		if err != nil {
			t.Errorf("GetPermission(evaluation) error: %v", err)
		}

		if !perm.CanAccessEvaluation {
			t.Error("evaluation role should have CanAccessEvaluation")
		}
	})

	// 测试护理角色仍然有效但无评测权限
	t.Run("legacy roles valid but no eval", func(t *testing.T) {
		legacyRoles := []string{"caregiver", "doctor", "family", "elder"}
		for _, role := range legacyRoles {
			if !IsValidRole(role) {
				t.Errorf("legacy role %q should still be valid", role)
			}

			if IsEvaluationRole(role) {
				t.Errorf("legacy role %q should NOT have evaluation permission", role)
			}
		}
	})
}
