package auth

import (
	"fmt"
)

// Role 角色类型
type Role string

// 标准角色定义 - 用于评测系统
const (
	RoleAdmin           Role = "admin"            // 管理员，全部权限
	RoleEvaluator       Role = "evaluator"        // 评测者，读取+评测权限
	RoleSecurityAuditor Role = "security_auditor" // 安全审计员，审计日志权限
)

// 废弃的旧角色（向后兼容护理系统，但不授予评测权限）
const (
	LegacyRoleCaregiver Role = "caregiver" // 护工
	LegacyRoleDoctor    Role = "doctor"    // 医生
	LegacyRoleFamily    Role = "family"    // 家属
	LegacyRoleElder     Role = "elder"     // 老人
)

// 旧角色别名（用于迁移兼容）
const (
	// "evaluation" 是评测者的旧别名，映射到 evaluator
	DeprecatedRoleEvaluation Role = "evaluation"
)

// Permission 权限定义
type Permission struct {
	// 评测系统权限
	CanAccessEvaluation  bool // 访问评测API（因果推理、模型遗忘等）
	CanAccessAuditLog    bool // 访问审计日志
	CanVerifyAuditChain  bool // 验证审计链
	CanAccessAllData     bool // 访问所有数据（管理员）

	// 护理系统权限（向后兼容）
	CanViewAllElders     bool // 查看所有老人
	CanEditHealthRecords bool // 编辑健康记录
	CanPrescribe         bool // 开处方
	CanViewSensitiveData bool // 查看敏感数据
	CanReceiveAlerts     bool // 接收告警
	CanCallCaregiver     bool // 呼叫护工
	CanViewOwnFamily     bool // 查看自己的家人
	CanManageElders      bool // 管理老人信息
}

// RolePermissions 角色权限映射
var RolePermissions = map[Role]Permission{
	// === 标准评测角色 ===
	RoleAdmin: {
		CanAccessEvaluation: true,
		CanAccessAuditLog:   true,
		CanVerifyAuditChain: true,
		CanAccessAllData:    true,
		// 护理权限（兼容）
		CanViewAllElders: true, CanEditHealthRecords: true, CanPrescribe: true,
		CanViewSensitiveData: true, CanReceiveAlerts: true, CanCallCaregiver: true,
		CanViewOwnFamily: true, CanManageElders: true,
	},
	RoleEvaluator: {
		CanAccessEvaluation: true,
		CanAccessAuditLog:   true,
		CanVerifyAuditChain: true,
		CanAccessAllData:    false,
		// 护理权限：评测者不涉及护理系统
	},
	RoleSecurityAuditor: {
		CanAccessEvaluation: true,
		CanAccessAuditLog:   true,
		CanVerifyAuditChain: true,
		CanAccessAllData:    false,
		// 护理权限：审计员不涉及护理系统
	},

	// === 废弃的护理角色（向后兼容，但无评测权限） ===
	LegacyRoleCaregiver: {
		CanAccessEvaluation: false, // 护理角色不能访问评测API
		CanViewAllElders:     false,
		CanEditHealthRecords: true,
		CanPrescribe:         false,
		CanViewSensitiveData: false,
		CanReceiveAlerts:     true,
		CanCallCaregiver:     false,
		CanViewOwnFamily:     false,
		CanManageElders:      false,
	},
	LegacyRoleDoctor: {
		CanAccessEvaluation: false, // 医生角色只用于护理系统，不涉及评测
		CanViewAllElders:     true,
		CanEditHealthRecords: true,
		CanPrescribe:         true,
		CanViewSensitiveData: true,
		CanReceiveAlerts:     true,
		CanCallCaregiver:     false,
		CanViewOwnFamily:     false,
		CanManageElders:      true,
	},
	LegacyRoleFamily: {
		CanAccessEvaluation: false,
		CanViewAllElders:     false,
		CanEditHealthRecords: false,
		CanPrescribe:         false,
		CanViewSensitiveData: false,
		CanReceiveAlerts:     true,
		CanCallCaregiver:     false,
		CanViewOwnFamily:     true,
		CanManageElders:      false,
	},
	LegacyRoleElder: {
		CanAccessEvaluation: false,
		CanViewAllElders:     false,
		CanEditHealthRecords: false,
		CanPrescribe:         false,
		CanViewSensitiveData: false,
		CanReceiveAlerts:     true,
		CanCallCaregiver:     true,
		CanViewOwnFamily:     false,
		CanManageElders:      false,
	},

	// === 旧别名（映射到新角色） ===
	DeprecatedRoleEvaluation: {
		CanAccessEvaluation: true,
		CanAccessAuditLog:   true,
		CanVerifyAuditChain: true,
		CanAccessAllData:    false,
	},
}

// GetPermission 获取角色权限
func GetPermission(role Role) (Permission, error) {
	perm, exists := RolePermissions[role]
	if !exists {
		return Permission{}, fmt.Errorf("未知角色: %s", role)
	}
	return perm, nil
}

// IsValidRole 验证角色是否有效
func IsValidRole(role string) bool {
	r := Role(role)
	_, exists := RolePermissions[r]
	return exists
}

// IsEvaluationRole 检查是否为评测角色（有评测权限）
func IsEvaluationRole(role string) bool {
	perm, err := GetPermission(Role(role))
	if err != nil {
		return false
	}
	return perm.CanAccessEvaluation
}

// IsAuditRole 检查是否为审计角色（有审计权限）
func IsAuditRole(role string) bool {
	perm, err := GetPermission(Role(role))
	if err != nil {
		return false
	}
	return perm.CanAccessAuditLog
}

// GetRoleName 获取角色中文名称
func GetRoleName(role Role) string {
	names := map[Role]string{
		RoleAdmin:           "管理员",
		RoleEvaluator:       "评测者",
		RoleSecurityAuditor: "安全审计员",
		LegacyRoleCaregiver: "护工",
		LegacyRoleDoctor:    "医生",
		LegacyRoleFamily:    "家属",
		LegacyRoleElder:     "老人",
	}
	return names[role]
}

// === 以下为护理系统兼容代码 ===

// ElderRelation 老人与用户的关系
type ElderRelation struct {
	ElderID  string // 老人ID
	UserID   string // 用户ID（护工、家属等）
	Role     Role   // 用户角色
	Relation string // 关系描述（如"负责护工"、"子女"、"配偶"）
}

// 内存存储（生产环境应使用数据库）
var (
	elderRelations = make(map[string][]ElderRelation) // key: elderID, value: 关联的用户列表
)

// AddElderRelation 添加老人关系
func AddElderRelation(elderID, userID string, role Role, relation string) {
	elderRelations[elderID] = append(elderRelations[elderID], ElderRelation{
		ElderID:  elderID,
		UserID:   userID,
		Role:     role,
		Relation: relation,
	})
}

// GetElderRelations 获取老人的所有关联用户
func GetElderRelations(elderID string) []ElderRelation {
	return elderRelations[elderID]
}

// GetUserElders 获取用户负责/关联的所有老人
func GetUserElders(userID string, role Role) []string {
	var elders []string
	for elderID, relations := range elderRelations {
		for _, rel := range relations {
			if rel.UserID == userID && rel.Role == role {
				elders = append(elders, elderID)
				break
			}
		}
	}
	return elders
}

// CanAccessElder 检查用户是否有权限访问某个老人的数据
func CanAccessElder(userID string, role Role, elderID string) bool {
	perm, err := GetPermission(role)
	if err != nil {
		return false
	}

	// 医生可以访问所有老人
	if perm.CanViewAllElders {
		return true
	}

	// 老人只能访问自己
	if role == LegacyRoleElder {
		return userID == elderID
	}

	// 护工和家属只能访问关联的老人
	relations := elderRelations[elderID]
	for _, rel := range relations {
		if rel.UserID == userID && rel.Role == role {
			return true
		}
	}

	return false
}

// InitDemoRelations 初始化演示数据（用于测试）
func InitDemoRelations() {
	// 清空现有数据
	elderRelations = make(map[string][]ElderRelation)

	// 老人1: 张奶奶 (elder_001)
	AddElderRelation("elder_001", "caregiver_001", LegacyRoleCaregiver, "负责护工")
	AddElderRelation("elder_001", "doctor_001", LegacyRoleDoctor, "主治医生")
	AddElderRelation("elder_001", "family_001", LegacyRoleFamily, "女儿")

	// 老人2: 李爷爷 (elder_002)
	AddElderRelation("elder_002", "caregiver_001", LegacyRoleCaregiver, "负责护工")
	AddElderRelation("elder_002", "doctor_001", LegacyRoleDoctor, "主治医生")
	AddElderRelation("elder_002", "family_002", LegacyRoleFamily, "儿子")

	// 老人3: 王奶奶 (elder_003)
	AddElderRelation("elder_003", "caregiver_002", LegacyRoleCaregiver, "负责护工")
	AddElderRelation("elder_003", "doctor_001", LegacyRoleDoctor, "主治医生")
	AddElderRelation("elder_003", "family_003", LegacyRoleFamily, "女儿")
}
