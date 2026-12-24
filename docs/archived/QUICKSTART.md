# 忆安智护 - 快速启动指南

> **归档说明**：本文件为 2026-10-21 的历史本地启动与旧演示话术手册（原根目录 `QUICKSTART.md`），其中演示数值为当时页面示例口径，不代表当前治理门禁结论。当前启动方式以根目录 `README.md` 和 `docs/setup/QUICK_START.md` 为准；本地编译脚本已移至 `scripts/start_server.ps1`。

## 🚀 启动服务器

### 方式一: 使用启动脚本 (推荐)

```powershell
cd D:\context\context-keeper-main
.\scripts\start_server.ps1
```

### 方式二: 直接编译并运行

```powershell
cd D:\context\context-keeper-main

# 编译
go build -tags http -o bin\context-keeper.exe .\cmd\server\main_http.go

# 运行
.\bin\context-keeper.exe
```

### 方式三: 直接运行(不编译)

```powershell
cd D:\context\context-keeper-main
go run -tags http .\cmd\server\main_http.go
```

**注意**: Windows下路径使用 `.\` 而不是 Linux 的斜杠

---

## 🌐 访问前端页面

服务器启动后(默认端口 8088):

### 核心演示页面
- **技术监控总控台**: http://localhost:8088/tech_dashboard.html
- **多模态脱敏演示**: http://localhost:8088/multimodal_demo.html  
- **因果推理可视化**: http://localhost:8088/causal_reasoning_viz.html
- **跨存储删除验证**: http://localhost:8088/deletion_proof.html

### 原有管理页面
- **竞赛控制台**: http://localhost:8088/competition_console.html
- **审计追踪**: http://localhost:8088/competition-audit.html

### API端点
- **健康检查**: http://localhost:8088/health
- **PCCM指标**: http://localhost:8088/api/v1/tech_dashboard/metrics/pccm_realtime
- **威胁统计**: http://localhost:8088/api/v1/tech_dashboard/metrics/threats/summary

---

## 🔑 认证说明

**开发环境**: 无需认证(CORS已配置)

**演示环境**: 使用评测Token
```javascript
// 浏览器控制台执行:
sessionStorage.setItem('auth_token', 'eval_token_placeholder');
```

**生产环境**: 需要真实JWT Token
```bash
# 登录获取Token
curl -X POST http://localhost:8088/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"demo","password":"demo123"}'

# 复制返回的token并在浏览器设置:
sessionStorage.setItem('auth_token', 'YOUR_REAL_TOKEN');
```

---

## 🐛 常见问题

### 问题1: "The system cannot find the path specified"

**原因**: Windows路径格式问题

**解决方案**:
```powershell
# ❌ 错误写法 (Linux风格)
go run -tags http cmd/server/main_http.go

# ✅ 正确写法 (Windows风格)
go run -tags http .\cmd\server\main_http.go
```

### 问题2: 端口8088已被占用

**检查占用进程**:
```powershell
netstat -ano | findstr :8088
```

**结束进程**:
```powershell
# 假设PID是12345
taskkill /PID 12345 /F
```

**或更换端口**:
```powershell
$env:HTTP_SERVER_PORT="8089"
.\scripts\start_server.ps1
```

### 问题3: API返回401未授权

**原因**: JWT Token缺失或过期

**解决方案**:
```javascript
// 浏览器控制台(F12)执行:
sessionStorage.setItem('auth_token', 'eval_token_placeholder');
location.reload();
```

### 问题4: 前端显示模拟数据

**原因**: API调用失败,自动降级到模拟数据

**检查步骤**:
1. 打开浏览器开发者工具 (F12)
2. 切换到 Network 标签
3. 刷新页面
4. 查看API请求状态码:
   - 200: 成功 ✓
   - 401: 需要认证
   - 404: 路由未注册
   - 500: 服务器错误

**解决**:
```powershell
# 检查服务器日志
.\bin\context-keeper.exe
# 查看路由注册信息:
# "✅ 技术监控台路由注册成功: /api/v1/tech_dashboard/*"
```

### 问题5: 编译失败 "package xxx is not in GOROOT"

**原因**: 缺少依赖包

**解决方案**:
```powershell
go mod download
go mod tidy
```

---

## 📊 验证部署成功

### 1. 健康检查
```powershell
curl http://localhost:8088/health
```

**期望输出**:
```json
{"status":"healthy","service":"context-keeper"}
```

### 2. API测试
```powershell
# 测试PCCM指标接口
curl http://localhost:8088/api/v1/tech_dashboard/metrics/pccm_realtime

# 测试威胁统计接口
curl http://localhost:8088/api/v1/tech_dashboard/metrics/threats/summary
```

### 3. 前端页面测试
在浏览器访问: http://localhost:8088/tech_dashboard.html

**预期效果**:
- ✅ 页面正常加载(无404)
- ✅ 科技感深色主题显示
- ✅ PCCM三维指标显示数值(87.3%, 92.1%, 78.6%, 94.7%)
- ✅ 威胁统计显示数值(23, 7, 2, 99.2%)
- ✅ 点击"刷新"按钮有loading动画

---

## 🎬 演示流程建议

### 完整演示 (5分钟)

**第1分钟: 技术监控台总览**
1. 打开 http://localhost:8088/tech_dashboard.html
2. 讲解四大技术突破模块
3. 点击"刷新PCCM指标"展示实时数据

**第2分钟: PCCM三维协同**
4. 滚动到"技术突破一"模块
5. 解释时间维/语义维/关系维
6. 展示RRF融合命中率94.7%

**第3分钟: 多模态脱敏**
7. 点击"多模态脱敏演示"按钮
8. 展示CASIA语音脱敏(94.7%→2.3%)
9. 展示MSR图像脱敏(检测召回率99.4%)
10. 讲解三级分类策略

**第4分钟: 因果推理纠偏**
11. 返回监控台,点击"因果推理可视化"
12. 播放纠偏动画
13. 展示PMI分数变化(0.82→0.23)

**第5分钟: 删除验证**
14. 点击"查看删除验证"
15. 展示三阶段流程
16. 讲解4存储完整性证明和ADL哈希链

---

## 📝 环境变量配置(可选)

创建 `.env` 文件:

```bash
# 服务配置
HTTP_SERVER_PORT=8088
HOST=0.0.0.0
GIN_MODE=release

# JWT配置
JWT_SECRET_KEY=your_secret_key_here

# 速率限制
RATE_LIMIT_PER_MIN=60
RATE_LIMIT_BURST=100

# CORS配置(生产环境)
ALLOWED_ORIGINS=https://your-domain.com

# 向量存储配置
VECTOR_STORE_TYPE=qdrant
VECTOR_DB_URL=http://localhost:6333
```

加载环境变量:
```powershell
# PowerShell 7+
Get-Content .env | ForEach-Object {
    if ($_ -match '^([^=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2])
    }
}

.\scripts\start_server.ps1
```

---

## 🔧 开发模式

**实时重载** (需要安装 air):
```powershell
# 安装air
go install github.com/cosmtrek/air@latest

# 使用air启动(自动重载)
air -c .air.toml
```

**调试模式**:
```powershell
$env:GIN_MODE="debug"
$env:LOG_LEVEL="debug"
.\bin\context-keeper.exe
```

---

## 📞 技术支持

**查看完整实施报告**:
```
D:\context\context-keeper-main\docs\competition\前端优化与技术监控台实施报告.md
```

**查看原始需求**:
```
D:\context\context-keeper-main\docs\PROJECT_HANDOFF_AI_AGENT_MEMORY_SECURITY.md
```

**日志位置**:
- 标准输出(直接打印到控制台)
- 如需保存: `.\bin\context-keeper.exe > logs\server.log 2>&1`

---

**祝演示顺利! 🎉**
