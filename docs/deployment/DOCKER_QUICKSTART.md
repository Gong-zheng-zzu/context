# Context-Keeper Docker快速启动指南

## 🚀 一键启动

```powershell
# Windows PowerShell
cd D:\context\context-keeper-main
docker compose up -d
```

```bash
# Linux/Mac
cd /path/to/context-keeper
docker-compose up -d
```

等待30秒后访问: http://localhost:8088/health

## ✅ 验证检查清单

### 基础检查

```powershell
# 1. 配置验证
docker compose config --quiet

# 2. 服务状态
docker compose ps

# 3. 健康检查
docker exec context-keeper curl -f http://localhost:8088/health
```

### 详细检查

```powershell
# 运行完整门禁脚本（Windows）
.\scripts\simple_docker_check.ps1

# 运行完整门禁脚本（Linux/Mac）
bash scripts/docker_gate_check.sh
```

## 📊 服务端口

| 服务 | 端口 | 用途 |
|------|------|------|
| Context-Keeper | 8088 | 主API服务 |
| Qdrant | 6333-6334 | 向量数据库 |
| Neo4j HTTP | 7474 | 图数据库Web界面 |
| Neo4j Bolt | 7687 | 图数据库协议 |
| TimescaleDB | 5432 | 时序数据库 |

## 🔧 常用命令

### 启动和停止

```powershell
# 启动所有服务
docker compose up -d

# 停止所有服务
docker compose stop

# 停止并删除容器
docker compose down

# 完全清理（包括数据卷）
docker compose down -v
```

### 查看日志

```powershell
# 查看所有日志
docker compose logs

# 查看特定服务日志
docker logs context-keeper
docker logs context-keeper-qdrant

# 实时跟踪日志
docker logs -f context-keeper
```

### 重建和更新

```powershell
# 重建镜像
docker compose build --no-cache

# 重建并启动
docker compose up -d --build

# 更新并重启特定服务
docker compose up -d --force-recreate context-keeper
```

## 🐛 故障排除

### 问题1: 容器无法启动

```powershell
# 检查日志
docker compose logs

# 检查端口占用
netstat -ano | findstr "8088"  # Windows
lsof -i :8088                  # Linux/Mac

# 清理并重启
docker compose down
docker compose up -d
```

### 问题2: 健康检查失败

```powershell
# 等待更长时间（服务可能还在初始化）
Start-Sleep -Seconds 60

# 进入容器检查
docker exec -it context-keeper sh
curl http://localhost:8088/health

# 查看应用日志
docker logs context-keeper --tail 50
```

### 问题3: 构建失败

```powershell
# 清理Docker缓存
docker system prune -a

# 重新构建
docker compose build --no-cache

# 查看构建详细输出
docker compose build --progress=plain
```

## 📝 门禁报告位置

所有门禁检查报告和日志保存在 `results/` 目录：

- `docker_gate_report.md` - 详细门禁报告
- `EXECUTION_SUMMARY.txt` - 执行摘要
- `DOCKER_TESTING_IMPROVEMENT.md` - 测试改进方案
- `context-keeper.log` - 应用日志
- `services_status.json` - 服务状态快照

## 🎯 下一步

1. **开发环境**: 参考 `DOCKER_TESTING_IMPROVEMENT.md` 设置测试环境
2. **CI/CD**: 参考改进文档集成到GitHub Actions/GitLab CI
3. **生产部署**: 查看 `config/` 目录配置生产环境变量

## 💡 提示

- 首次启动可能需要较长时间下载镜像和初始化数据库
- 确保本地端口8088, 6333, 7474, 7687, 5432未被占用
- Windows用户建议使用Docker Desktop并分配足够内存（至少4GB）
- 生产环境请修改 `docker-compose.yml` 中的默认密码

## 📚 更多文档

- [Docker测试改进方案](results/DOCKER_TESTING_IMPROVEMENT.md)
- [故障排除指南](results/TROUBLESHOOTING_DOCKER.md)
- [门禁脚本说明](results/README_DOCKER_GATE.md)
- [完整门禁报告](results/docker_gate_report.md)

---

**问题反馈**: 如遇到问题，请查看 `results/` 目录中的日志和报告
