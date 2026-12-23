# Docker门禁故障排除指南

## 已解决问题

### 1. onnxruntime_go构建约束问题

**问题描述**:
```
github.com/yalue/onnxruntime_go: build constraints exclude all Go files
```

**根本原因**:
- `fastembed-go` 包间接依赖 `onnxruntime_go`
- `onnxruntime_go` 需要CGO支持且有特定的构建约束
- 当设置 `CGO_ENABLED=0` 时，该包无法编译

**解决方案** (多个方案按优先级排列):

#### 方案1: 保持CGO_ENABLED=1（已采用）
```dockerfile
ENV CGO_ENABLED=1 \
    GOOS=linux \
    GOARCH=amd64
```

优点:
- 允许所有依赖正常编译
- 无需修改go.mod或代码

缺点:
- 需要安装C编译器（gcc, g++, musl-dev）
- 构建时间稍长
- 镜像体积略大

#### 方案2: 移除go mod tidy（已采用）
```dockerfile
# 不执行go mod tidy，直接使用已验证的go.sum
RUN export VERSION=${VERSION:-docker} && \
    go build -tags "http" \
        -ldflags="-s -w ..." \
        -o ./bin/context-keeper \
        ./cmd/server/
```

优点:
- 避免重新解析依赖导致的构建问题
- 使用已验证的依赖锁定

#### 方案3: 排除未使用的依赖（备选）
如果fastembed未被使用，可以从go.mod中移除：
```bash
go mod edit -dropreplace github.com/anush008/fastembed-go
go mod tidy
```

### 2. Dockerfile语法错误

**问题**: RUN命令行首缺少命令

**修复前**:
```dockerfile
RUN # 设置构建信息
    export VERSION=...
```

**修复后**:
```dockerfile
RUN export VERSION=${VERSION:-docker} && \
    export BUILD_TIME=...
```

### 3. CGO配置矛盾

**问题**: 需要平衡CGO需求与编译简易性

**当前配置**:
- 构建阶段: `CGO_ENABLED=1` (支持所有依赖)
- 运行时镜像: 不需要CGO依赖
- 测试阶段: 根据测试类型选择CGO配置

**验证方法**:
```bash
# 在容器中验证CGO配置
docker exec context-keeper go env CGO_ENABLED

# 验证二进制文件类型
docker exec context-keeper file /app/bin/context-keeper
```

## 常见问题诊断

### 构建失败

**步骤1: 检查Docker构建日志**
```powershell
Get-Content results\docker_build.log | Select-String -Pattern "error|ERROR|failed" | Select-Object -Last 30
```

**步骤2: 验证go.mod和go.sum一致性**
```bash
docker run --rm -v ${PWD}:/app -w /app golang:1.25-alpine go mod verify
```

**步骤3: 检查构建依赖**
```bash
# 检查是否安装了必要的构建工具
docker run --rm -v ${PWD}:/app -w /app golang:1.25-alpine sh -c "apk info gcc g++ musl-dev"
```

### 服务启动失败

**步骤1: 检查容器日志**
```bash
docker logs context-keeper --tail 100
```

**步骤2: 检查健康检查状态**
```bash
docker inspect --format='{{json .State.Health}}' context-keeper | jq
```

**步骤3: 手动测试二进制文件**
```bash
docker exec context-keeper /app/bin/context-keeper --version
```

### Go测试失败

**步骤1: 检查CGO配置**
```bash
docker exec context-keeper go env | grep CGO
```

**步骤2: 单独运行失败的测试**
```bash
docker exec context-keeper go test -tags http ./internal/security -v
```

**步骤3: 检查测试依赖**
```bash
docker exec context-keeper go list -m all | grep -i test
```

## 性能优化建议

### 1. 使用构建缓存
```dockerfile
# 先复制go.mod和go.sum以利用缓存
COPY go.mod go.sum ./
RUN go mod download && go mod verify

# 再复制源代码
COPY cmd/ ./cmd/
COPY internal/ ./internal/
```

### 2. 多阶段构建优化
```dockerfile
# 构建阶段使用完整工具链
FROM golang:1.25-alpine AS builder
RUN apk add --no-cache gcc g++ musl-dev

# 运行时镜像仅包含必要依赖
FROM alpine:3.19
RUN apk add --no-cache ca-certificates tzdata curl
```

### 3. 减小镜像体积
```dockerfile
# 使用-ldflags优化
go build -ldflags="-s -w" ...

# 清理构建缓存
RUN rm -rf /var/cache/apk/* /root/.cache/go-build
```

## 门禁检查清单

### 构建前检查
- [ ] Docker Compose配置验证: `docker compose config --quiet`
- [ ] go.mod和go.sum完整性
- [ ] 必要文件存在（Dockerfile, config/.env等）
- [ ] 端口未被占用

### 构建阶段检查
- [ ] Go模块下载成功
- [ ] 依赖验证通过: `go mod verify`
- [ ] 源代码编译成功
- [ ] 二进制文件生成

### 运行时检查
- [ ] 容器成功启动
- [ ] 健康检查通过
- [ ] /health端点响应200
- [ ] 日志无ERROR级别错误

### 测试阶段检查
- [ ] Go单元测试通过
- [ ] Python冒烟测试通过（fixture + live）
- [ ] 测试覆盖率生成成功

## 回滚策略

### 快速回滚到上一个可用版本
```bash
# 1. 停止当前服务
docker compose down

# 2. 使用上一个标签的镜像
docker tag context-keeper:latest context-keeper:broken
docker tag context-keeper:previous context-keeper:latest

# 3. 重新启动
docker compose up -d
```

### 清理并重建
```bash
# 完全清理
docker compose down -v
docker system prune -a --volumes

# 重新构建
docker compose up -d --build
```

## 参考资源

### 官方文档
- Go Build Tags: https://pkg.go.dev/cmd/go#hdr-Build_constraints
- Docker Multi-stage Builds: https://docs.docker.com/build/building/multi-stage/
- Alpine Package Management: https://wiki.alpinelinux.org/wiki/Alpine_Linux_package_management

### 项目文档
- Docker门禁README: `results/README_DOCKER_GATE.md`
- 门禁检查脚本: `scripts/docker_gate_check.sh`
- 快速检查脚本: `scripts/quick_docker_check.ps1`
- 诊断工具: `scripts/diagnose_docker.ps1`

---

**最后更新**: 2026-10-21  
**维护者**: Context-Keeper DevOps Team
