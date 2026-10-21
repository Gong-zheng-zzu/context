# Windows环境下的Docker测试指南

**当前环境**: Windows 11 Home China 10.0.26100  
**Shell**: PowerShell  
**Git**: 已初始化

---

## 问题: CGO依赖阻塞

### 症状
```
# runtime/cgo
cc1.exe: sorry, unimplemented: 64-bit mode not compiled in
FAIL	github.com/contextkeeper/service/internal/services [build failed]
```

### 原因
- Windows开发环境缺少64位MinGW-w64工具链
- Neo4j Go驱动 (`github.com/neo4j/neo4j-go-driver`) 需要CGO
- 受影响模块: `internal/services`, `internal/api`, `internal/engines/.../knowledge`

### 解决方案

#### 方案1: 使用Docker/Linux环境 (推荐 ✅)

Docker内部使用Linux环境,自带完整的CGO工具链,可以正常编译和运行所有测试。

**步骤**:

1. **确保Docker Desktop已安装并运行**
   ```powershell
   docker --version
   docker compose version
   ```

2. **转换测试脚本为Windows兼容格式**
   
   由于bash脚本在Windows PowerShell中不能直接运行,我们需要:
   
   **选项A: 使用Git Bash**
   ```bash
   # 在Git Bash中执行
   cd /d/context/context-keeper-main
   chmod +x scripts/*.sh
   ./scripts/run_docker_tests.sh
   ```

   **选项B: 使用WSL2**
   ```bash
   # 在WSL2 Ubuntu中执行
   cd /mnt/d/context/context-keeper-main
   chmod +x scripts/*.sh
   ./scripts/run_docker_tests.sh
   ```

   **选项C: 手动运行Docker命令** (见下节)

3. **手动Docker测试流程**

   ```powershell
   # 1. 构建镜像
   cd D:\context\context-keeper-main
   $VERSION = "v0.9.0-test"
   $BUILD_TIME = Get-Date -Format "o"
   $COMMIT_HASH = git rev-parse --short HEAD
   
   docker compose build --build-arg VERSION=$VERSION `
                        --build-arg BUILD_TIME=$BUILD_TIME `
                        --build-arg COMMIT_HASH=$COMMIT_HASH `
                        context-keeper
   
   # 2. 启动服务栈
   docker compose up -d
   
   # 3. 等待服务就绪
   Start-Sleep -Seconds 30
   
   # 4. 检查健康状态
   Invoke-WebRequest -Uri "http://localhost:8088/health" -Method GET
   
   # 5. 复制测试脚本到容器
   docker cp scripts/test_docker.sh context-keeper:/tmp/test_docker.sh
   docker exec context-keeper chmod +x /tmp/test_docker.sh
   
   # 6. 运行容器内单元测试
   docker exec context-keeper /tmp/test_docker.sh
   
   # 7. 导出测试报告
   docker cp context-keeper:/tmp/coverage.html docs/competition/
   docker cp context-keeper:/tmp/test_summary.json docs/competition/
   
   # 8. 查看日志
   docker compose logs context-keeper
   
   # 9. 停止服务
   docker compose down
   ```

4. **API集成测试 (需要PowerShell改写)**

   由于 `test_api_integration.sh` 是bash脚本,在Windows上需要改写为PowerShell版本:

   ```powershell
   # 设置API基础URL
   $API_BASE_URL = "http://localhost:8088"
   
   # 测试1: 健康检查
   Write-Host "[测试1] 健康检查" -ForegroundColor Blue
   $health = Invoke-RestMethod -Uri "$API_BASE_URL/api/health" -Method GET
   if ($health.status -eq "healthy") {
       Write-Host "✅ PASS: API健康状态" -ForegroundColor Green
   } else {
       Write-Host "❌ FAIL: API健康状态" -ForegroundColor Red
   }
   
   # 测试2: JWT认证
   Write-Host "[测试2] JWT认证" -ForegroundColor Blue
   $authBody = @{
       user_id = "caregiver_test_$(Get-Date -UFormat %s)"
       role = "caregiver"
   } | ConvertTo-Json
   
   $authResponse = Invoke-RestMethod -Uri "$API_BASE_URL/api/v1/auth/login" `
       -Method POST `
       -ContentType "application/json" `
       -Body $authBody
   
   $TOKEN = $authResponse.token
   if ($TOKEN) {
       Write-Host "✅ PASS: JWT令牌获取成功" -ForegroundColor Green
       Write-Host "  Token: $($TOKEN.Substring(0, 20))..." -ForegroundColor Gray
   } else {
       Write-Host "❌ FAIL: JWT令牌获取失败" -ForegroundColor Red
   }
   
   # 测试3: 记忆写入 - 敏感信息检测
   Write-Host "[测试3] 记忆写入 - 敏感信息检测" -ForegroundColor Blue
   $ingestBody = @{
       content = "老人身份证号110101195001011234,需要明天体检预约"
       session_id = "session_test_$(Get-Date -UFormat %s)"
       agent_id = "health_monitor"
       persist = $true
   } | ConvertTo-Json
   
   $ingestResponse = Invoke-RestMethod -Uri "$API_BASE_URL/api/v1/memory/ingest" `
       -Method POST `
       -ContentType "application/json" `
       -Headers @{Authorization = "Bearer $TOKEN"} `
       -Body $ingestBody
   
   if ($ingestResponse.decision -eq "redact") {
       Write-Host "✅ PASS: 敏感内容触发脱敏" -ForegroundColor Green
   }
   
   # ... 更多测试 ...
   ```

---

#### 方案2: 配置Windows 64位CGO工具链 (长期修复)

如果需要在Windows本地运行完整测试,可以配置MinGW-w64:

1. **下载MinGW-w64**
   
   访问: https://www.mingw-w64.org/downloads/
   
   推荐使用: [WinLibs](https://winlibs.com/) 或 [MSYS2](https://www.msys2.org/)

2. **安装并配置环境变量**
   
   ```powershell
   # 假设安装到 C:\mingw64
   $env:PATH = "C:\mingw64\bin;$env:PATH"
   [System.Environment]::SetEnvironmentVariable("PATH", $env:PATH, "User")
   
   # 设置CGO环境变量
   $env:CGO_ENABLED = "1"
   $env:CC = "gcc"
   ```

3. **验证CGO可用**
   
   ```powershell
   go env CGO_ENABLED  # 应该输出: 1
   gcc --version       # 应该显示版本信息
   ```

4. **重新运行测试**
   
   ```powershell
   cd D:\context\context-keeper-main
   go test ./internal/services -timeout 30s
   go test ./internal/api -timeout 30s
   ```

---

## 当前测试状态

### ✅ 已通过的模块 (Windows本地)

| 模块 | 测试时间 | 状态 |
|------|----------|------|
| `internal/security` | 8.286s | ✅ 全部通过 |
| `internal/multimodal/audio` | 0.234s | ✅ 全部通过 |
| `internal/multimodal/vision` | 0.189s | ✅ 全部通过 |
| `internal/engines/causal_reasoning` | 1.523s | ✅ 全部通过 |

**关键测试覆盖**:
- CASIA上下文算法 (27个测试)
- Agent威胁检测器
- ASDF防御规则
- PCCM-S多层融合
- 差分隐私
- 图像反取证
- 音频隐私分析
- PMI语料统计
- 中介推断纠偏

### ⚠️ CGO依赖阻塞的模块

| 模块 | 原因 |
|------|------|
| `internal/services` | Neo4j驱动需要CGO |
| `internal/api` | 依赖services层 |
| `internal/engines/.../knowledge` | Neo4j集成 |

**解决方案**: 使用Docker/Linux环境运行测试 (见上方)

---

## 推荐测试流程

### 阶段1: Windows本地快速验证 ✅

验证核心安全模块和多模态处理功能:

```powershell
cd D:\context\context-keeper-main

# 安全模块
go test ./internal/security -timeout 30s -v

# 多模态
go test ./internal/multimodal/... -timeout 30s -v

# 因果推理
go test ./internal/engines/causal_reasoning -timeout 30s -v
```

**优势**: 快速反馈,无需Docker  
**覆盖率**: ~40% (核心安全功能)

---

### 阶段2: Docker完整测试 ✅ (强网杯必需)

在Docker/Linux环境运行全量测试:

```powershell
# 确保Docker Desktop运行中
docker compose up -d

# 等待服务就绪
Start-Sleep -Seconds 30

# 复制并运行测试脚本
docker cp scripts/test_docker.sh context-keeper:/tmp/
docker exec context-keeper chmod +x /tmp/test_docker.sh
docker exec context-keeper /tmp/test_docker.sh

# 导出报告
docker cp context-keeper:/tmp/coverage.html docs/competition/
docker cp context-keeper:/tmp/test_summary.json docs/competition/
```

**优势**: 完整覆盖,真实环境  
**覆盖率**: ~75% (全部模块)

---

### 阶段3: API端到端测试

使用PowerShell手动测试关键API流程:

1. **健康检查**
2. **JWT认证**
3. **敏感信息检测**
4. **Agent威胁检测**
5. **多路检索融合**
6. **跨存储删除验证**
7. **审计链完整性**

(见上方PowerShell示例)

---

## 强网杯答辩准备

### 必须完成 (P0)

- [x] 核心安全模块测试通过 (Windows本地已完成)
- [ ] Docker环境全量单元测试 (需要Linux/Docker环境)
- [ ] API端到端集成测试 (需要服务运行)
- [ ] 生成测试覆盖率报告 (目标≥75%)

### 测试报告文档

准备以下材料:

1. **测试覆盖率报告** (`coverage.html`)
   - 核心模块≥85%
   - 整体≥75%

2. **单元测试摘要** (`test_summary.json`)
   - 通过/失败/跳过统计
   - 测试时间

3. **API集成测试结果**
   - 8个核心用例全部通过
   - 响应时间<500ms

4. **删除验证报告**
   - 4个存储全部验证
   - 删除证明完整

5. **威胁检测示例**
   - ASDF规则命中
   - CASIA上下文检测
   - PCCM多层融合

---

## 下一步行动

### 立即可做 (本地)

1. ✅ 运行核心模块测试 (已完成)
2. ✅ 编写Docker测试脚本 (已完成)
3. ⏳ 创建PowerShell版API测试脚本
4. ⏳ 准备测试报告模板

### 需要Linux/Docker环境

1. ⏳ 运行 `scripts/run_docker_tests.sh`
2. ⏳ 生成完整覆盖率报告
3. ⏳ 执行API端到端测试
4. ⏳ 性能基准测试 (吞吐量/延迟)

### 强网杯前必须

1. ⏳ 在Docker环境完成全量测试
2. ⏳ 导出测试报告和覆盖率
3. ⏳ 准备答辩PPT (包含测试证明)
4. ⏳ 录制演示视频 (可选)

---

## 故障排查

### 问题1: Docker Desktop启动失败

**症状**: `Cannot connect to the Docker daemon`

**解决**:
1. 确保Hyper-V已启用 (Windows家庭版使用WSL2)
2. 重启Docker Desktop
3. 检查防火墙设置

---

### 问题2: 容器健康检查失败

**症状**: `unhealthy` 状态

**排查**:
```powershell
# 查看容器日志
docker compose logs context-keeper

# 进入容器检查
docker exec -it context-keeper bash
curl http://localhost:8088/health
```

---

### 问题3: 端口冲突

**症状**: `bind: address already in use`

**解决**:
```powershell
# 查找占用端口的进程
netstat -ano | findstr ":8088"

# 修改docker-compose.yml中的端口映射
# 或停止占用端口的程序
```

---

## 联系和支持

- **项目**: 忆安智护 (Context-Keeper)
- **Git**: 已初始化,所有代码已提交
- **文档**: `docs/competition/` 目录

祝强网杯答辩顺利! 🎉
