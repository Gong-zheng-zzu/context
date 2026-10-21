#!/bin/bash
# Docker环境快速启动和测试脚本
# 一键完成: 构建 -> 启动 -> 测试 -> 报告

set -e

# 颜色
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo "========================================"
echo "Context-Keeper Docker完整测试流程"
echo "========================================"
echo

# 步骤1: 检查Docker环境
echo -e "${BLUE}[步骤1/6]${NC} 检查Docker环境"
if ! command -v docker &> /dev/null; then
    echo -e "${RED}❌ Docker未安装${NC}"
    exit 1
fi

if ! command -v docker-compose &> /dev/null && ! docker compose version &> /dev/null; then
    echo -e "${RED}❌ Docker Compose未安装${NC}"
    exit 1
fi

echo -e "${GREEN}✅ Docker环境正常${NC}"
docker --version
if docker compose version &> /dev/null; then
    docker compose version
else
    docker-compose --version
fi
echo

# 步骤2: 清理旧容器 (可选)
echo -e "${BLUE}[步骤2/6]${NC} 清理旧容器"
read -p "是否清理旧容器和数据? (y/N): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo "停止并删除容器..."
    if docker compose version &> /dev/null; then
        docker compose down -v
    else
        docker-compose down -v
    fi
    echo -e "${GREEN}✅ 清理完成${NC}"
else
    echo -e "${YELLOW}⏭️  跳过清理${NC}"
fi
echo

# 步骤3: 构建Docker镜像
echo -e "${BLUE}[步骤3/6]${NC} 构建Context-Keeper镜像"
BUILD_TIME=$(date -Iseconds)
COMMIT_HASH=$(git rev-parse --short HEAD 2>/dev/null || echo "unknown")
VERSION="v0.9.0-test"

echo "构建参数:"
echo "  VERSION: $VERSION"
echo "  BUILD_TIME: $BUILD_TIME"
echo "  COMMIT_HASH: $COMMIT_HASH"
echo

if docker compose version &> /dev/null; then
    docker compose build --build-arg VERSION=$VERSION \
                         --build-arg BUILD_TIME=$BUILD_TIME \
                         --build-arg COMMIT_HASH=$COMMIT_HASH \
                         context-keeper
else
    docker-compose build --build-arg VERSION=$VERSION \
                        --build-arg BUILD_TIME=$BUILD_TIME \
                        --build-arg COMMIT_HASH=$COMMIT_HASH \
                        context-keeper
fi

echo -e "${GREEN}✅ 镜像构建完成${NC}"
echo

# 步骤4: 启动服务栈
echo -e "${BLUE}[步骤4/6]${NC} 启动服务栈"
if docker compose version &> /dev/null; then
    docker compose up -d
else
    docker-compose up -d
fi

echo "等待服务健康检查..."
sleep 10

# 检查各个服务状态
echo "服务状态:"
if docker compose version &> /dev/null; then
    docker compose ps
else
    docker-compose ps
fi
echo

# 等待Context-Keeper服务就绪
echo "等待Context-Keeper API启动..."
MAX_RETRIES=30
RETRY_COUNT=0
while [ $RETRY_COUNT -lt $MAX_RETRIES ]; do
    if curl -s http://localhost:8088/health > /dev/null 2>&1; then
        echo -e "${GREEN}✅ API已启动${NC}"
        break
    fi
    echo -n "."
    sleep 2
    ((RETRY_COUNT++))
done

if [ $RETRY_COUNT -eq $MAX_RETRIES ]; then
    echo -e "${RED}❌ API启动超时${NC}"
    echo "查看日志:"
    if docker compose version &> /dev/null; then
        docker compose logs --tail=50 context-keeper
    else
        docker-compose logs --tail=50 context-keeper
    fi
    exit 1
fi
echo

# 步骤5: 运行容器内单元测试
echo -e "${BLUE}[步骤5/6]${NC} 运行容器内单元测试"
echo "复制测试脚本到容器..."
docker cp ./scripts/test_docker.sh context-keeper:/tmp/test_docker.sh
docker exec context-keeper chmod +x /tmp/test_docker.sh

echo "执行单元测试..."
if docker exec context-keeper /tmp/test_docker.sh; then
    echo -e "${GREEN}✅ 单元测试通过${NC}"
    UNIT_TEST_PASSED=true
else
    echo -e "${RED}❌ 单元测试失败${NC}"
    UNIT_TEST_PASSED=false
fi

# 导出测试报告
echo "导出测试报告..."
docker cp context-keeper:/tmp/coverage.html ./docs/competition/ 2>/dev/null || true
docker cp context-keeper:/tmp/test_summary.json ./docs/competition/ 2>/dev/null || true
echo

# 步骤6: 运行API集成测试
echo -e "${BLUE}[步骤6/6]${NC} 运行API集成测试"
export API_BASE_URL=http://localhost:8088

if bash ./scripts/test_api_integration.sh; then
    echo -e "${GREEN}✅ API集成测试通过${NC}"
    API_TEST_PASSED=true
else
    echo -e "${RED}❌ API集成测试失败${NC}"
    API_TEST_PASSED=false
fi
echo

# 最终总结
echo "========================================"
echo "测试总结"
echo "========================================"
echo -e "Docker构建: ${GREEN}✅ 成功${NC}"
echo -e "服务启动: ${GREEN}✅ 成功${NC}"
if [ "$UNIT_TEST_PASSED" = true ]; then
    echo -e "单元测试: ${GREEN}✅ 通过${NC}"
else
    echo -e "单元测试: ${RED}❌ 失败${NC}"
fi

if [ "$API_TEST_PASSED" = true ]; then
    echo -e "API集成测试: ${GREEN}✅ 通过${NC}"
else
    echo -e "API集成测试: ${RED}❌ 失败${NC}"
fi
echo

# 显示服务访问信息
echo "========================================"
echo "服务访问信息"
echo "========================================"
echo "API地址: http://localhost:8088"
echo "健康检查: http://localhost:8088/health"
echo "Qdrant: http://localhost:6333/dashboard"
echo "Neo4j: http://localhost:7474 (用户名:neo4j 密码:neo4j_password)"
echo

echo "查看日志:"
if docker compose version &> /dev/null; then
    echo "  docker compose logs -f context-keeper"
else
    echo "  docker-compose logs -f context-keeper"
fi

echo
echo "停止服务:"
if docker compose version &> /dev/null; then
    echo "  docker compose down"
else
    echo "  docker-compose down"
fi
echo

# 生成测试报告摘要
cat > ./docs/competition/docker_test_summary.md <<EOF
# Docker环境测试报告

**测试时间**: $(date '+%Y-%m-%d %H:%M:%S')
**Git版本**: $COMMIT_HASH
**镜像版本**: $VERSION

---

## 测试结果

| 测试项 | 状态 |
|--------|------|
| Docker镜像构建 | ✅ 通过 |
| 服务栈启动 | ✅ 通过 |
| 单元测试 | $([ "$UNIT_TEST_PASSED" = true ] && echo "✅ 通过" || echo "❌ 失败") |
| API集成测试 | $([ "$API_TEST_PASSED" = true ] && echo "✅ 通过" || echo "❌ 失败") |

---

## 服务信息

- **API端点**: http://localhost:8088
- **Qdrant**: http://localhost:6333
- **Neo4j**: http://localhost:7474
- **TimescaleDB**: localhost:5432

---

## 测试覆盖

详细测试覆盖率报告: [coverage.html](coverage.html)
单元测试详情: [test_summary.json](test_summary.json)

---

## 下一步

$(if [ "$UNIT_TEST_PASSED" = true ] && [ "$API_TEST_PASSED" = true ]; then
    echo "所有测试通过! 可以进行性能基准测试和长期稳定性测试。"
else
    echo "存在失败的测试,请检查日志并修复问题。"
fi)
EOF

echo -e "${GREEN}测试报告已保存到: docs/competition/docker_test_summary.md${NC}"

# 返回退出码
if [ "$UNIT_TEST_PASSED" = true ] && [ "$API_TEST_PASSED" = true ]; then
    exit 0
else
    exit 1
fi
