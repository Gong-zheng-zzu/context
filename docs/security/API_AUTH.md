# API 权限与角色管理

## 概述

本文档详细说明了忆安智护（Context-Keeper）系统的角色定义、权限范围及API访问控制规则。

## 角色定义

### 标准评测角色

系统定义了三个标准角色用于评测和审计场景：

| 角色 | 英文名 | 权限范围 | 适用场景 |
|------|--------|---------|---------|
| **管理员** | `admin` | 全部权限（评测+护理+管理） | 系统管理、全局操作 |
| **评测者** | `evaluator` | 评测API、审计日志 | 模型评测、因果推理审核 |
| **安全审计员** | `security_auditor` | 评测API、审计日志、审计链验证 | 安全审计、日志分析 |

### 废弃的护理角色（向后兼容）

以下角色仅用于护理系统的基础CRUD操作，**无法访问评测API**：

| 角色 | 英文名 | 权限范围 | 限制 |
|------|--------|---------|------|
| 护工 | `caregiver` | 编辑健康记录、接收告警 | ❌ 无评测权限 |
| 医生 | `doctor` | 查看所有老人、开处方、管理用户 | ❌ 无评测权限 |
| 家属 | `family` | 查看自己的家人、接收通知 | ❌ 无评测权限 |
| 老人 | `elder` | 查看自己的信息、呼叫护工 | ❌ 无评测权限 |

### 旧角色别名

为保证向后兼容，系统支持以下别名：

- `evaluation` → 映射到 `evaluator` 角色权限

## 权限矩阵

### 评测系统权限

| 功能 | admin | evaluator | security_auditor | caregiver | doctor | family | elder |
|------|-------|-----------|------------------|-----------|--------|--------|-------|
| 访问评测API | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| 访问审计日志 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| 验证审计链 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| 因果推理审核 | ✅ | ✅ | ✅ | ❌ | ✅* | ❌ | ❌ |
| 模型遗忘 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| 访问所有数据 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |

*注：`doctor` 角色保留对因果推理审核的访问权限以支持旧系统兼容。

### 护理系统权限

| 功能 | admin | doctor | caregiver | family | elder |
|------|-------|--------|-----------|--------|-------|
| 查看所有老人 | ✅ | ✅ | ❌ | ❌ | ❌ |
| 编辑健康记录 | ✅ | ✅ | ✅ | ❌ | ❌ |
| 开处方 | ✅ | ✅ | ❌ | ❌ | ❌ |
| 查看敏感数据 | ✅ | ✅ | ❌ | ❌ | ❌ |
| 管理老人信息 | ✅ | ✅ | ❌ | ❌ | ❌ |
| 用户管理 | ✅ | ✅ | ❌ | ❌ | ❌ |

## API端点与所需角色

### 评测相关API

#### 模型遗忘 (`/api/model-unlearning`)

- **所需角色**: `admin` | `evaluator` | `security_auditor` | `evaluation`
- **端点**:
  - `POST /api/model-unlearning/jobs` - 创建遗忘任务
  - `GET /api/model-unlearning/jobs/:job_id` - 查询任务状态
  - `POST /api/model-unlearning/jobs/:job_id/verify` - 验证遗忘结果

#### 因果推理审核 (`/api/causal-review`)

- **所需角色**: `admin` | `evaluator` | `security_auditor` | `doctor` | `evaluation`
- **端点**:
  - `POST /api/causal-review` - 提交审核记录
  - `GET /api/causal-review` - 查询审核列表

#### 审计API (`/api/v1/audit`)

- **所需角色**: `admin` | `evaluator` | `security_auditor` | `evaluation`
- **端点**:
  - `GET /api/v1/audit/traces/:trace_id` - 查询追踪证据
  - `GET /api/v1/audit/verify` - 验证审计链

### 护理相关API

#### 用户管理 (`/api/users`)

- **所需角色**: `admin` | `doctor` (写操作)
- **所有角色**: 可查看自己的信息
- **端点**:
  - `GET /api/users/:user_id` - 查看用户信息
  - `POST /api/users` - 创建用户
  - `PUT /api/users/:user_id` - 更新用户信息

#### 会话管理 (`/api/sessions`)

- **所需角色**: `admin` | `doctor` (查看所有会话)
- **所有角色**: 可查看自己的会话
- **端点**:
  - `GET /api/sessions` - 查询会话列表
  - `GET /api/sessions/:session_id` - 查看会话详情

## JWT Token 生成

### Token 结构

```json
{
  "user_id": "user_001",
  "tenant_id": "tenant_001",
  "workspace_id": "workspace_001",
  "role": "evaluator",
  "exp": 1735689600,
  "iat": 1735603200,
  "iss": "context-keeper"
}
```

### 登录生成Token

```bash
POST /api/auth/login
Content-Type: application/json

{
  "user_id": "eval_user_001",
  "password": "demo_password",
  "workspace_id": "eval_workspace"
}
```

**响应**:

```json
{
  "success": true,
  "data": {
    "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    "user_id": "eval_user_001",
    "workspace_id": "eval_workspace",
    "expires_in": 86400
  }
}
```

### 使用Token访问API

```bash
GET /api/v1/audit/verify
Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
```

## 角色升级指南

### 从护理角色迁移到评测角色

如果您之前使用护理角色（`caregiver`, `doctor`, `family`, `elder`）访问系统，现在需要访问评测API，请按以下步骤升级：

#### 1. 确定新角色

| 原角色 | 建议新角色 | 理由 |
|--------|-----------|------|
| `doctor` | `evaluator` | 医生角色通常需要评测和审核权限 |
| `caregiver` | `evaluator` | 护工如需参与评测 |
| - | `security_auditor` | 专门负责安全审计的人员 |
| - | `admin` | 系统管理员 |

#### 2. 更新Token生成逻辑

**旧方式**（只支持护理系统）:

```go
token, err := middleware.GenerateTokenWithRole(userID, workspaceID, "doctor")
```

**新方式**（支持评测系统）:

```go
token, err := middleware.GenerateTokenWithRole(userID, workspaceID, "evaluator")
```

#### 3. 验证新Token

使用新Token访问评测API验证权限：

```bash
# 验证审计链访问权限
curl -X GET \
  http://localhost:8080/api/v1/audit/verify \
  -H "Authorization: Bearer <NEW_TOKEN>"

# 期望返回
{
  "success": true,
  "stage": "audit_verify",
  "status": "verified"
}
```

#### 4. 兼容性说明

- ✅ 旧的护理角色Token仍然有效，可以访问护理系统API
- ✅ 旧的护理角色Token **无法**访问评测API（会返回403 Forbidden）
- ✅ 新的评测角色Token可以访问评测API
- ✅ `admin` 角色同时拥有护理和评测权限
- ✅ 旧的 `evaluation` 别名继续有效，映射到 `evaluator` 权限

## 环境变量配置

### JWT密钥

```bash
# 必需：JWT签名密钥
JWT_SECRET=your-secret-key-min-32-chars
```

### 评测用户ID（可选）

用于兼容旧系统的环境变量配置：

```bash
# 评测用户ID（默认: eval_user_001）
EVAL_USER_ID=eval_user_001

# 评测会话ID（默认: eval_retrieval_test）
EVAL_SESSION_ID=eval_retrieval_test
```

**说明**: 如果Token中没有合适的角色，系统会检查 `user_id` 是否匹配 `EVAL_USER_ID`，匹配则授予评测权限。

## 错误响应

### 401 Unauthorized - Token无效

```json
{
  "success": false,
  "error": "Token验证失败: token is expired"
}
```

### 403 Forbidden - 权限不足

```json
{
  "success": false,
  "trace_id": "trace_12345",
  "stage": "model_unlearning",
  "error": "model unlearning requires evaluation scope"
}
```

### 角色无效

```json
{
  "success": false,
  "error": "invalid role claim"
}
```

## 安全建议

1. **JWT_SECRET 必须安全**: 使用至少32字符的随机字符串
2. **Token过期时间**: 默认24小时，可通过刷新Token延长
3. **最小权限原则**: 仅授予用户完成任务所需的最小角色
4. **定期审计**: 使用 `security_auditor` 角色定期检查审计日志
5. **避免硬编码**: 不要在代码中硬编码用户ID或角色

## 开发测试

### 测试凭证

系统内置以下测试用户（仅在 `DEMO_AUTH=true` 时有效）：

```go
// 护理系统测试用户
"caregiver_001": {}, // 护工
"doctor_001": {},    // 医生
"family_001": {},    // 家属
"elder_001": {},     // 老人

// 评测系统测试用户
"eval_user_001": {}, // 评测用户
```

### 运行角色测试

```bash
cd D:\context\context-keeper-main
go test ./internal/auth/... -v
```

## 技术实现

### 角色验证代码示例

```go
import (
	"github.com/contextkeeper/service/internal/auth"
	"github.com/contextkeeper/service/internal/middleware"
)

// 检查是否有评测权限
func requireEvaluationRole(c *gin.Context) bool {
	role, _ := middleware.GetRole(c)
	if !auth.IsEvaluationRole(role) {
		c.JSON(403, gin.H{"error": "insufficient permissions"})
		return false
	}
	return true
}

// 检查是否有审计权限
func requireAuditRole(c *gin.Context) bool {
	role, _ := middleware.GetRole(c)
	if !auth.IsAuditRole(role) {
		c.JSON(403, gin.H{"error": "audit permission required"})
		return false
	}
	return true
}
```

### 中间件集成

```go
// 评测API路由组
evalGroup := router.Group("/api/evaluation")
evalGroup.Use(middleware.JWTAuth())
evalGroup.Use(requireEvaluationRoleMiddleware())
{
	evalGroup.POST("/causal-review", handler.CreateCausalReview)
	evalGroup.POST("/model-unlearning/jobs", handler.CreateUnlearningJob)
}

// 审计API路由组
auditGroup := router.Group("/api/v1/audit")
auditGroup.Use(middleware.JWTAuth())
auditGroup.Use(requireAuditRoleMiddleware())
{
	auditGroup.GET("/traces/:trace_id", handler.HandleAuditTrace)
	auditGroup.GET("/verify", handler.HandleAuditChainVerify)
}
```

## 常见问题

### Q: 为什么护理角色无法访问评测API？

A: 护理角色（`caregiver`, `doctor`, `family`, `elder`）是为护理系统设计的，不涉及模型评测。评测API需要使用专门的评测角色（`evaluator`, `security_auditor`, `admin`）。

### Q: 旧的 `evaluation` 角色还能用吗？

A: 可以。`evaluation` 作为旧别名仍然有效，系统会将其映射到 `evaluator` 权限。

### Q: `doctor` 角色为什么能访问因果推理审核？

A: 为了向后兼容旧系统，`doctor` 角色保留了对因果推理审核API的访问权限。但其他评测API（如模型遗忘）仍需评测角色。

### Q: 如何同时支持护理和评测功能？

A: 使用 `admin` 角色，它同时拥有护理系统和评测系统的全部权限。

### Q: Token中没有 `role` 字段怎么办？

A: 系统会检查环境变量 `EVAL_USER_ID`，如果 `user_id` 匹配，则授予评测权限。这是为了兼容旧Token。

## 版本历史

- **v2.0** (2026-10): 引入标准评测角色（evaluator, security_auditor），统一角色契约
- **v1.0** (2025-05): 初始护理角色系统（caregiver, doctor, family, elder）

---

**维护者**: Context-Keeper 团队  
**最后更新**: 2026-10-21
