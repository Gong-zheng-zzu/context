# Context-Keeper Docker测试改进方案

## 当前架构分析

### 现状

当前Dockerfile采用**多阶段构建**：

1. **构建阶段** (`golang:1.25-alpine AS builder`)
   - ✅ 编译Go代码
   - ✅ 下载依赖
   - ❌ 未执行测试

2. **运行时阶段** (`alpine:3.19`)
   - ✅ 轻量级运行时
   - ✅ 只包含二进制文件
   - ❌ 无法运行测试（缺少Go/Python）

### 问题

- Go单元测试无法在运行时容器中执行（无Go编译器）
- Python冒烟测试无法在运行时容器中执行（无Python）
- 门禁脚本假设运行时环境有完整工具链

## 改进方案

### 方案A：在Dockerfile中添加测试阶段（推荐）

修改Dockerfile，在构建阶段后添加测试阶段：

```dockerfile
# ================================
# 第一阶段：构建阶段
# ================================
FROM golang:1.25-alpine AS builder
WORKDIR /app
# ... 现有构建步骤 ...

# ================================
# 第二阶段：测试阶段
# ================================
FROM builder AS tester

# 安装Python用于集成测试
RUN apk add --no-cache python3 py3-pip

# 复制Python测试脚本
COPY experiments/ ./experiments/

# 安装Python依赖
RUN pip3 install requests --break-system-packages

# 运行Go测试
RUN go test -tags http ./... -v -timeout 10m

# 运行Go静态检查
RUN go vet ./...

# 运行Go模块验证
RUN go mod verify

# 注意：Python冒烟测试需要服务运行，放在CI管道中执行

# ================================
# 第三阶段：运行时镜像（保持不变）
# ================================
FROM alpine:3.19
# ... 现有运行时步骤 ...
```

**使用方法**：

```powershell
# 构建并运行测试阶段
docker build --target tester -t context-keeper:test .

# 如果测试通过，构建最终镜像
docker build -t context-keeper:latest .

# 或一次性构建（测试失败会中止）
docker build -t context-keeper:latest .  # 默认构建所有阶段
```

### 方案B：独立测试容器

创建专门的测试Docker Compose配置：

**docker-compose.test.yml**:

```yaml
version: '3.8'

services:
  # 继承现有服务
  qdrant:
    extends:
      file: docker-compose.yml
      service: qdrant
  
  neo4j:
    extends:
      file: docker-compose.yml
      service: neo4j
  
  timescaledb:
    extends:
      file: docker-compose.yml
      service: timescaledb
  
  # 测试运行器
  test-runner:
    build:
      context: .
      target: tester  # 使用测试阶段
    depends_on:
      - qdrant
      - neo4j
      - timescaledb
    environment:
      - QDRANT_URL=http://qdrant:6333
      - NEO4J_URL=bolt://neo4j:7687
      - TIMESCALE_URL=postgresql://timescaledb:5432/context_keeper
    command: |
      sh -c "
        echo '=== Running Go Tests ==='
        go test -tags http ./... -v
        
        echo '=== Running Go Vet ==='
        go vet ./...
        
        echo '=== Running Go Mod Verify ==='
        go mod verify
        
        echo '=== All Tests Passed ==='
      "
```

**使用方法**：

```powershell
# 运行测试
docker compose -f docker-compose.test.yml up --abort-on-container-exit test-runner

# 查看测试结果
docker compose -f docker-compose.test.yml logs test-runner
```

### 方案C：CI/CD集成（与Docker构建配合）

**GitHub Actions示例** (`.github/workflows/docker-gate.yml`):

```yaml
name: Docker Gate Check

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    
    steps:
      - uses: actions/checkout@v3
      
      - name: Build test stage
        run: docker build --target tester -t context-keeper:test .
      
      - name: Start services
        run: docker compose up -d qdrant neo4j timescaledb
      
      - name: Wait for services
        run: sleep 30
      
      - name: Build and start app
        run: docker compose up -d context-keeper
      
      - name: Run smoke tests
        run: |
          docker exec context-keeper python experiments/scripts/smoke_test.py --mode fixture
          docker exec context-keeper python experiments/scripts/smoke_test.py --mode live --base-url http://localhost:8088
      
      - name: Collect logs
        if: failure()
        run: |
          docker compose logs > docker-logs.txt
      
      - name: Upload logs
        if: failure()
        uses: actions/upload-artifact@v3
        with:
          name: docker-logs
          path: docker-logs.txt
```

## 推荐实施路径

### 短期（立即实施）

1. **修改Dockerfile** - 添加测试阶段（方案A）
   ```bash
   优先级: 高
   工作量: 2-3小时
   影响: 在Docker构建时捕获编译和单元测试错误
   ```

2. **创建测试脚本**
   ```bash
   scripts/docker_build_with_tests.sh  # Linux/Mac
   scripts/docker_build_with_tests.ps1  # Windows
   ```

### 中期（1-2周内）

3. **CI/CD集成** - 自动化测试（方案C）
   ```bash
   优先级: 中
   工作量: 1天
   影响: 每次提交自动运行完整门禁
   ```

4. **独立测试环境** - 本地开发测试（方案B）
   ```bash
   优先级: 中
   工作量: 半天
   影响: 开发者本地快速验证
   ```

### 长期（持续改进）

5. **性能测试集成**
   - 添加负载测试
   - 内存泄漏检测
   - 响应时间基准

6. **安全扫描**
   - Trivy漏洞扫描
   - 依赖安全检查
   - 容器配置审计

## 示例实现

### scripts/docker_build_with_tests.ps1

```powershell
# Context-Keeper带测试的Docker构建脚本
param(
    [switch]$SkipTests,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

Write-Host "=== Context-Keeper Docker构建（带测试）===" -ForegroundColor Cyan

# 1. 构建测试阶段
if (-not $SkipTests) {
    Write-Host "`n[1/4] 构建测试阶段..." -ForegroundColor Yellow
    docker build --target tester -t context-keeper:test .
    
    if ($LASTEXITCODE -ne 0) {
        Write-Host "❌ 测试阶段构建失败" -ForegroundColor Red
        exit 1
    }
    Write-Host "✅ 测试通过" -ForegroundColor Green
}

# 2. 构建最终镜像
Write-Host "`n[2/4] 构建生产镜像..." -ForegroundColor Yellow
docker build -t context-keeper:latest .

if ($LASTEXITCODE -ne 0) {
    Write-Host "❌ 生产镜像构建失败" -ForegroundColor Red
    exit 1
}

# 3. 启动服务
Write-Host "`n[3/4] 启动服务..." -ForegroundColor Yellow
docker compose up -d

Write-Host "`n等待服务就绪（30秒）..."
Start-Sleep -Seconds 30

# 4. 健康检查
Write-Host "`n[4/4] 健康检查..." -ForegroundColor Yellow
$health = docker exec context-keeper curl -f -s http://localhost:8088/health

if ($LASTEXITCODE -eq 0) {
    Write-Host "✅ 服务健康" -ForegroundColor Green
} else {
    Write-Host "❌ 健康检查失败" -ForegroundColor Red
    exit 1
}

Write-Host "`n🎉 Docker构建和部署成功!" -ForegroundColor Green
docker compose ps
```

## 测试覆盖目标

### 构建时测试（在Docker中）

- ✅ Go单元测试
- ✅ Go静态检查 (vet)
- ✅ Go模块验证
- ❌ Python测试（需要运行的服务，应在CI中）

### 运行时测试（在CI/本地）

- ✅ HTTP健康检查
- ✅ Python fixture测试
- ✅ Python live测试
- ✅ 端到端冒烟测试

## 预期效果

实施方案A后：

1. **更早发现问题**
   - 编译错误在构建时立即发现
   - 单元测试失败阻止镜像生成

2. **更快的反馈循环**
   - 开发者推送代码后5-10分钟知道结果
   - 无需等待完整部署

3. **更高的信心**
   - 每个Docker镜像都通过测试
   - 减少生产环境问题

## 迁移检查清单

- [ ] 修改Dockerfile添加tester阶段
- [ ] 创建docker_build_with_tests.ps1脚本
- [ ] 更新README.md文档
- [ ] 在CI/CD中集成新的构建流程
- [ ] 团队培训新的构建流程
- [ ] 监控构建时间变化
- [ ] 收集反馈并优化

---

**文档版本**: 1.0  
**创建时间**: 2026-10-21  
**维护者**: Context-Keeper团队
