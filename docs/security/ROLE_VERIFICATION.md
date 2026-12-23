# 角色权限验证指南

## 概述

本文档提供了验证忆安智护（Context-Keeper）系统角色权限的步骤和命令。

## 运行测试

### 1. 角色定义测试

验证所有角色定义和权限映射：

```bash
cd D:\context\context-keeper-main
go test ./internal/auth/... -v
```

**预期输出**：
```
PASS: TestIsValidRole
PASS: TestIsEvaluationRole  
PASS: TestIsAuditRole
PASS: TestGetPermission
PASS: TestRolePermissionConsistency
PASS: TestCanAccessElder
PASS: TestGetRoleName
PASS: TestBackwardCompatibility
```

### 2. JWT中间件测试

验证JWT验证和角色校验：

```bash
go test ./internal/middleware/... -v
```

**预期输出**：
```
PASS: TestJWTAuthRejectsUnknownRoleClaim
```

### 3. API权限测试

验证各个API的角色权限：

```bash
# 模型遗忘API测试
go test ./internal/api/... -v -run TestModelUnlearning

# 审计API测试  
go test ./internal/api/... -v -run TestAudit

# 因果推理测试
go test ./internal/api/... -v -run TestCausalReview
```

## 手动测试

### 1. 启动服务

```bash
cd D:\context\context-keeper-main
go run cmd/server/main.go
```

### 2. 获取Token

#### 获取评测者Token

```bash
curl -X POST http://localhost:8080/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "eval_user_001",
    "password": "demo",
    "workspace_id": "eval_workspace"
  }'
```

**响应示例**：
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

#### 获取护工Token

```bash
curl -X POST http://localhost:8080/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "caregiver_001",
    "password": "demo",
    "workspace_id": "care_workspace"
  }'
```

### 3. 测试评测API访问

#### 测试审计验证（需要评测角色）

使用**评测者Token** - 应该成功：

```bash
export EVAL_TOKEN="<evaluator_token>"
curl -X GET http://localhost:8080/api/v1/audit/verify \
  -H "Authorization: Bearer $EVAL_TOKEN"
```

**预期响应**（成功）：
```json
{
  "success": true,
  "stage": "audit_verify",
  "status": "verified"
}
```

使用**护工Token** - 应该被拒绝：

```bash
export CARE_TOKEN="<caregiver_token>"
curl -X GET http://localhost:8080/api/v1/audit/verify \
  -H "Authorization: Bearer $CARE_TOKEN"
```

**预期响应**（拒绝）：
```json
{
  "success": false,
  "error": "evaluator, admin or security_auditor role is required"
}
```

#### 测试模型遗忘API（需要评测角色）

使用**评测者Token** - 应该成功（虽然功能未实现）：

```bash
curl -X POST http://localhost:8080/api/model-unlearning/jobs \
  -H "Authorization: Bearer $EVAL_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "model_name": "test_model",
    "forget_data": ["test1", "test2"]
  }'
```

**预期响应**（服务不可用，但权限通过）：
```json
{
  "success": false,
  "status": "model_unlearning_not_run",
  "reason": "parameter-update worker not configured"
}
```

使用**护工Token** - 应该被拒绝：

```bash
curl -X POST http://localhost:8080/api/model-unlearning/jobs \
  -H "Authorization: Bearer $CARE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{}'
```

**预期响应**（拒绝）：
```json
{
  "success": false,
  "error": "model unlearning requires evaluation scope"
}
```

### 4. 测试向后兼容性

#### 测试 "evaluation" 旧别名

生成带有 "evaluation" 角色的Token（需要修改代码或使用测试工具）：

```bash
# 使用内部测试工具生成Token
go run internal/tools/generate_token.go --role evaluation --user eval_test
```

验证该Token可以访问评测API：

```bash
curl -X GET http://localhost:8080/api/v1/audit/verify \
  -H "Authorization: Bearer $EVALUATION_TOKEN"
```

**预期**：应该成功访问（与 evaluator 角色相同权限）

#### 测试旧护理角色仍然有效

使用 `doctor` Token访问因果推理审核（向后兼容）：

```bash
curl -X GET http://localhost:8080/api/causal-review \
  -H "Authorization: Bearer $DOCTOR_TOKEN"
```

**预期**：应该成功（doctor 角色保留因果推理权限）

使用 `doctor` Token访问模型遗忘（不兼容）：

```bash
curl -X POST http://localhost:8080/api/model-unlearning/jobs \
  -H "Authorization: Bearer $DOCTOR_TOKEN"
```

**预期**：应该被拒绝（doctor 角色无模型遗忘权限）

## 验证清单

使用以下清单确保所有角色权限正确实施：

### ✅ 角色定义测试
- [ ] 所有标准角色有效（admin, evaluator, security_auditor）
- [ ] 所有护理角色有效（caregiver, doctor, family, elder）
- [ ] 旧别名有效（evaluation）
- [ ] 无效角色被拒绝

### ✅ 评测权限测试
- [ ] admin 可以访问所有评测API
- [ ] evaluator 可以访问所有评测API
- [ ] security_auditor 可以访问所有评测API
- [ ] evaluation 别名可以访问所有评测API
- [ ] 所有护理角色不能访问评测API（除了特殊兼容）

### ✅ 审计权限测试
- [ ] admin 可以访问审计API
- [ ] evaluator 可以访问审计API
- [ ] security_auditor 可以访问审计API
- [ ] 护理角色不能访问审计API

### ✅ 向后兼容性测试
- [ ] doctor 可以访问因果推理审核API
- [ ] doctor 不能访问模型遗忘API
- [ ] 护工可以访问护理CRUD API
- [ ] 旧Token仍然有效（角色字段正确）

### ✅ 权限隔离测试
- [ ] 护理角色无法越权访问评测API
- [ ] 评测角色（非admin）无法访问管理员功能
- [ ] 无角色Token被正确拒绝

## 常见问题排查

### Q: 测试失败 - "invalid role claim"

**原因**：JWT Token中的角色不在有效角色列表中。

**解决**：
1. 检查 `internal/auth/roles.go` 中的 `RolePermissions` 映射
2. 确保Token生成时使用有效角色名称
3. 验证 `IsValidRole()` 函数返回 true

### Q: 403 Forbidden - "evaluation scope required"

**原因**：使用的角色没有评测权限。

**解决**：
1. 检查Token中的角色字段
2. 确保角色是 `admin`, `evaluator`, `security_auditor` 或 `evaluation`
3. 查看 `internal/auth/roles.go` 中的 `CanAccessEvaluation` 权限

### Q: 旧的护理角色无法登录

**原因**：护理角色仍然有效，可能是密码或用户ID问题。

**解决**：
1. 检查 `internal/auth/credentials.go` 中的测试用户列表
2. 确保 `DEMO_AUTH=true` 环境变量设置
3. 验证用户名和密码正确

### Q: doctor 角色为什么能访问因果推理但不能访问模型遗忘？

**原因**：为了向后兼容，`doctor` 角色保留了对某些评测API的访问权限。

**说明**：
- `doctor` 可以访问：因果推理审核（历史兼容）
- `doctor` 不能访问：模型遗忘、审计链验证（需要专门的评测角色）

## 测试报告模板

完成测试后，使用以下模板记录结果：

```
### 角色权限测试报告

**测试日期**: 2026-10-21
**测试人员**: [你的名字]
**系统版本**: v2.0

#### 测试结果

| 测试项 | 状态 | 备注 |
|--------|------|------|
| 角色定义测试 | ✅ PASS | 所有角色正确定义 |
| 评测权限测试 | ✅ PASS | admin/evaluator/security_auditor 可访问 |
| 审计权限测试 | ✅ PASS | 审计角色可访问审计API |
| 向后兼容测试 | ✅ PASS | doctor 兼容因果推理，护理角色正常 |
| 权限隔离测试 | ✅ PASS | 护理角色无法访问评测API |

#### 问题记录

无

#### 建议

系统角色权限已正确统一，建议更新用户文档并通知相关开发人员。
```

## 附录：环境变量

测试时需要设置的环境变量：

```bash
# JWT签名密钥（必需）
export JWT_SECRET="your-secret-key-min-32-characters"

# 启用演示认证（测试环境）
export DEMO_AUTH=true

# 评测用户ID（可选，用于环境变量兼容）
export EVAL_USER_ID=eval_user_001

# 评测会话ID（可选）
export EVAL_SESSION_ID=eval_retrieval_test
```

## 参考文档

- [API权限文档](API_AUTH.md) - 完整的角色和权限说明
- `internal/auth/roles.go` - 角色定义实现
- `internal/auth/roles_test.go` - 角色测试用例
- `internal/middleware/jwt_auth.go` - JWT验证中间件

---

**维护者**: Context-Keeper 团队  
**最后更新**: 2026-10-21
