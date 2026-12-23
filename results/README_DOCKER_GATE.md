# Docker门禁检查指南

本目录包含用于验证Context-Keeper Docker环境完整性的门禁脚本。

## 📋 门禁检查项

### 核心检查
1. ✅ Docker Compose配置验证
2. ✅ Docker镜像构建
3. ✅ 所有服务启动（Qdrant, Neo4j, TimescaleDB, Context-Keeper）
4. ✅ Go模块完整性（`go mod verify`）
5. ✅ Go静态检查（`go vet`）
6. ✅ Go单元测试（含http build tag）
7. ✅ HTTP健康检查（`/health`端点）
8. ✅ Python冒烟测试（fixture模式）
9. ✅ Python冒烟测试（live模式）
10. ✅ 日志与配置指纹收集

## 🚀 使用方法

### Linux/macOS（完整版）

```bash
cd /path/to/context-keeper-main
chmod +x scripts/docker_gate_check.sh
./scripts/docker_gate_check.sh
```

**输出文件**:
- `results/docker_gate_report.md` - 完整的门禁报告
- `results/*.log` - 各步骤详细日志

### Windows（快速版）

```powershell
cd D:\context\context-keeper-main
.\scripts\quick_docker_check.ps1
```

**参数选项**:
- `-SkipBuild` - 跳过镜像构建步骤
- `-Verbose` - 显示详细输出

**示例**:
```powershell
# 完整检查（包含构建）
.\scripts\quick_docker_check.ps1

# 跳过构建，仅验证运行状态
.\scripts\quick_docker_check.ps1 -SkipBuild

# 详细模式
.\scripts\quick_docker_check.ps1 -Verbose
```

## 🔧 关键配置

### CGO编译修复

Dockerfile已配置`CGO_ENABLED=0`以避免Linux容器中的CGO编译问题：

```dockerfile
ENV CGO_ENABLED=0 \
    GOOS=linux \
    GOARCH=amd64
```

### Build Tags

Go测试使用`-tags http`确保HTTP模式正确编译：

```bash
go test -tags http ./... -v
```

### Python测试模式

- **fixture模式**: 离线测试，不依赖服务和凭证
- **live模式**: 在线API测试，需要服务运行

## 📊 门禁标准

| 检查项 | 标准 |
|--------|------|
| Docker Compose | `config --quiet` 无错误 |
| Go模块 | `go mod verify` 通过 |
| Go静态检查 | `go vet ./...` 无警告 |
| Go单元测试 | 所有测试通过 |
| 健康检查 | `/health` 返回200 |
| 冒烟测试(Fixture) | 离线合约验证通过 |
| 冒烟测试(Live) | API可达且合约有效 |

## 🐛 常见问题

### 1. CGO编译错误

**现象**: `undefined reference to ...`

**解决**: 确保Dockerfile设置`CGO_ENABLED=0`

### 2. 服务启动超时

**现象**: healthcheck失败

**解决**: 
```bash
# 增加启动等待时间
docker compose ps
docker logs context-keeper
```

### 3. Python测试失败

**现象**: 认证或API调用失败

**解决**: 检查环境变量
```bash
docker exec context-keeper printenv | grep -E 'DEMO_AUTH|JWT'
```

### 4. Go测试超时

**现象**: 测试运行时间过长

**解决**: 使用`-short`标志
```bash
docker exec context-keeper go test -tags http ./... -short
```

## 📁 输出结构

```
results/
├── docker_gate_report.md      # 完整门禁报告
├── docker_build.log           # 构建日志
├── docker_up.log              # 服务启动日志
├── docker_ps.log              # 服务状态
├── go_mod_verify.log          # Go模块验证
├── go_vet.log                 # 静态检查
├── go_test.log                # 单元测试
├── go_coverage.log            # 覆盖率
├── health_check.log           # 健康检查
├── smoke_test_fixture.log     # Fixture测试
├── smoke_test_live.log        # Live测试
├── context-keeper.log         # 主应用日志
├── qdrant.log                 # Qdrant日志
├── timescaledb.log            # TimescaleDB日志
└── neo4j.log                  # Neo4j日志
```

## 🔄 CI/CD集成

### GitHub Actions示例

```yaml
name: Docker Gate Check

on: [push, pull_request]

jobs:
  gate-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      
      - name: Run Docker Gate Check
        run: |
          chmod +x scripts/docker_gate_check.sh
          ./scripts/docker_gate_check.sh
      
      - name: Upload Gate Report
        if: always()
        uses: actions/upload-artifact@v3
        with:
          name: gate-report
          path: results/
```

## 📞 故障排查

### 查看服务日志
```bash
# 实时日志
docker compose logs -f context-keeper

# 最后100行
docker logs context-keeper --tail 100
```

### 进入容器调试
```bash
# 进入主容器
docker exec -it context-keeper sh

# 检查环境
go version
go env
python --version
```

### 手动执行测试
```bash
# Go测试
docker exec context-keeper go test -tags http ./internal/security -v

# Python测试
docker exec context-keeper python -m pytest experiments/scripts/test_smoke_test.py
```

## 🎯 性能基准

- **镜像构建**: ~3-5分钟（首次），~1-2分钟（缓存）
- **服务启动**: ~30-45秒（包含健康检查）
- **Go测试**: ~2-5分钟（完整），~30秒（-short）
- **Python测试**: ~5-10秒（fixture），~15-30秒（live）
- **总计**: ~10-15分钟（完整门禁）

## 📝 维护日志

### 2026-10-21
- ✅ 创建`docker_gate_check.sh`（Linux/macOS完整版）
- ✅ 创建`quick_docker_check.ps1`（Windows快速版）
- ✅ 修复Dockerfile CGO配置（`CGO_ENABLED=0`）
- ✅ 添加http build tag支持
- ✅ 完善门禁报告生成逻辑

---

**维护者**: Context-Keeper DevOps Team  
**最后更新**: 2026-10-21
