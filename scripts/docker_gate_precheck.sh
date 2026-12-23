#!/bin/bash
# Docker门禁预检脚本
# 在执行完整门禁前快速验证环境是否就绪

set -e

# 颜色定义
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

PRECHECK_PASSED=0
PRECHECK_FAILED=0

echo "========================================"
echo "Context-Keeper Docker门禁预检"
echo "========================================"
echo

# 预检函数
precheck() {
    local name="$1"
    local command="$2"

    echo -n "检查 $name ... "

    if eval "$command" > /dev/null 2>&1; then
        echo -e "${GREEN}✅ 通过${NC}"
        ((PRECHECK_PASSED++))
        return 0
    else
        echo -e "${RED}❌ 失败${NC}"
        ((PRECHECK_FAILED++))
        return 1
    fi
}

# 1. 检查Docker
if ! precheck "Docker守护进程" "docker info"; then
    echo -e "${RED}Docker未运行，请先启动Docker${NC}"
    exit 1
fi

# 2. 检查Docker Compose
if ! precheck "Docker Compose" "docker compose version"; then
    echo -e "${RED}Docker Compose不可用${NC}"
    exit 1
fi

# 3. 检查docker-compose.yml
if ! precheck "docker-compose.yml配置" "docker compose config --quiet"; then
    echo -e "${YELLOW}docker-compose.yml配置有问题，运行以下命令查看详情:${NC}"
    echo "  docker compose config"
    exit 1
fi

# 4. 检查必要文件
echo
echo "检查必要文件:"
REQUIRED_FILES=(
    "Dockerfile"
    "go.mod"
    "go.sum"
    "config/.env"
    "scripts/docker-entrypoint.sh"
)

for file in "${REQUIRED_FILES[@]}"; do
    if [ -f "$file" ]; then
        echo -e "  ${GREEN}✅${NC} $file"
        ((PRECHECK_PASSED++))
    else
        echo -e "  ${RED}❌${NC} $file (缺失)"
        ((PRECHECK_FAILED++))
    fi
done

# 5. 检查磁盘空间
echo
echo "检查磁盘空间:"
AVAILABLE_SPACE=$(df -h . | tail -1 | awk '{print $4}')
echo "  可用空间: $AVAILABLE_SPACE"

# 6. 检查端口占用
echo
echo "检查端口占用:"
PORTS=(6333 5432 7474 7687 8088)
for port in "${PORTS[@]}"; do
    if netstat -tuln 2>/dev/null | grep -q ":$port " || ss -tuln 2>/dev/null | grep -q ":$port "; then
        # 检查是否是Docker容器占用
        if docker ps --format '{{.Names}}\t{{.Ports}}' | grep -q ":$port"; then
            echo -e "  ${GREEN}✅${NC} 端口 $port (Docker容器占用，正常)"
        else
            echo -e "  ${YELLOW}⚠️${NC}  端口 $port (被其他进程占用)"
            ((PRECHECK_FAILED++))
        fi
    else
        echo -e "  ${GREEN}✅${NC} 端口 $port (可用)"
        ((PRECHECK_PASSED++))
    fi
done

# 7. 检查已有容器状态
echo
echo "检查已有容器状态:"
if docker ps -a --format '{{.Names}}' | grep -q "^context-keeper$"; then
    CONTAINER_STATUS=$(docker inspect --format='{{.State.Status}}' context-keeper 2>/dev/null)
    if [ "$CONTAINER_STATUS" = "running" ]; then
        echo -e "  ${GREEN}✅${NC} context-keeper容器正在运行"
        HEALTH_STATUS=$(docker inspect --format='{{.State.Health.Status}}' context-keeper 2>/dev/null || echo "no-health")
        if [ "$HEALTH_STATUS" != "no-health" ]; then
            echo "     健康状态: $HEALTH_STATUS"
        fi
    else
        echo -e "  ${YELLOW}⚠️${NC}  context-keeper容器存在但未运行 (状态: $CONTAINER_STATUS)"
    fi
else
    echo -e "  ${BLUE}ℹ️${NC}  context-keeper容器不存在 (首次部署)"
fi

# 8. 检查Docker镜像
echo
echo "检查Docker镜像:"
if docker images | grep -q "^context-keeper "; then
    IMAGE_SIZE=$(docker images --format "{{.Size}}" context-keeper:latest 2>/dev/null || echo "未知")
    echo -e "  ${GREEN}✅${NC} context-keeper镜像存在 (大小: $IMAGE_SIZE)"
else
    echo -e "  ${BLUE}ℹ️${NC}  context-keeper镜像不存在 (需要构建)"
fi

# 9. 检查环境变量
echo
echo "检查环境变量:"
if [ -n "$DEMO_AUTH_PASSWORD" ]; then
    echo -e "  ${GREEN}✅${NC} DEMO_AUTH_PASSWORD 已设置"
else
    echo -e "  ${YELLOW}⚠️${NC}  DEMO_AUTH_PASSWORD 未设置 (将使用默认值)"
fi

# 10. 汇总
echo
echo "========================================"
echo "预检汇总"
echo "========================================"
echo -e "通过项: ${GREEN}$PRECHECK_PASSED${NC}"
echo -e "失败项: ${RED}$PRECHECK_FAILED${NC}"

if [ $PRECHECK_FAILED -eq 0 ]; then
    echo
    echo -e "${GREEN}✅ 预检通过，可以执行完整门禁检查${NC}"
    echo
    echo "建议执行步骤:"
    echo "  1. Linux/macOS: ./scripts/docker_gate_check.sh"
    echo "  2. Windows:     .\\scripts\\quick_docker_check.ps1"
    echo
    exit 0
else
    echo
    echo -e "${RED}❌ 预检发现问题，请先解决后再执行完整门禁${NC}"
    echo
    echo "常见问题解决方案:"
    echo "  • 端口被占用: 停止占用端口的进程或修改docker-compose.yml中的端口映射"
    echo "  • 配置文件缺失: 从示例文件复制，例如 cp config/.env.example config/.env"
    echo "  • Docker未运行: 启动Docker Desktop或Docker守护进程"
    echo
    exit 1
fi
