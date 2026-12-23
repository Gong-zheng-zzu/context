#!/bin/bash
# Docker/Linux环境完整门禁脚本
# 确保所有测试在Docker容器环境中通过

set -e

# ========================================
# 配置与初始化
# ========================================

# 颜色定义
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 工作目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
RESULTS_DIR="$PROJECT_ROOT/results"
REPORT_FILE="$RESULTS_DIR/docker_gate_report.md"

# 确保结果目录存在
mkdir -p "$RESULTS_DIR"

# 日志函数
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# 测试结果统计
TOTAL_CHECKS=0
PASSED_CHECKS=0
FAILED_CHECKS=0
WARNINGS=0

# 记录测试结果
record_check() {
    local name="$1"
    local status="$2"
    local message="$3"

    ((TOTAL_CHECKS++))

    if [ "$status" = "PASS" ]; then
        ((PASSED_CHECKS++))
        log_success "$name: $message"
    elif [ "$status" = "FAIL" ]; then
        ((FAILED_CHECKS++))
        log_error "$name: $message"
    else
        ((WARNINGS++))
        log_warning "$name: $message"
    fi
}

# ========================================
# 开始门禁检查
# ========================================

echo "========================================"
echo "Context-Keeper Docker门禁检查"
echo "========================================"
echo "项目根目录: $PROJECT_ROOT"
echo "报告输出: $REPORT_FILE"
echo "开始时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo "========================================"
echo

# 初始化报告
cat > "$REPORT_FILE" <<EOF
# Context-Keeper Docker门禁报告

**生成时间**: $(date '+%Y-%m-%d %H:%M:%S')
**环境**: Docker/Linux
**工作目录**: $PROJECT_ROOT

---

## 门禁检查清单

EOF

# ========================================
# 第1步: 验证Docker Compose配置
# ========================================

log_info "第1步: 验证Docker Compose配置"
echo "### 1. Docker Compose配置验证" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

if docker compose -f "$PROJECT_ROOT/docker-compose.yml" config --quiet; then
    record_check "Docker Compose配置" "PASS" "配置文件有效"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "Docker Compose配置" "FAIL" "配置文件无效"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第2步: 构建Docker镜像
# ========================================

log_info "第2步: 构建Docker镜像"
echo "### 2. Docker镜像构建" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

cd "$PROJECT_ROOT"

if docker compose build --no-cache context-keeper 2>&1 | tee "$RESULTS_DIR/docker_build.log"; then
    record_check "Docker镜像构建" "PASS" "镜像构建成功"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "Docker镜像构建" "FAIL" "镜像构建失败"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
    echo >> "$REPORT_FILE"
    echo "**构建日志**: 见 \`results/docker_build.log\`" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第3步: 启动所有服务
# ========================================

log_info "第3步: 启动所有Docker服务"
echo "### 3. Docker服务启动" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

if docker compose up -d --build 2>&1 | tee "$RESULTS_DIR/docker_up.log"; then
    record_check "Docker服务启动" "PASS" "所有服务已启动"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "Docker服务启动" "FAIL" "服务启动失败"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# 等待服务健康检查
log_info "等待服务健康检查..."
sleep 30

# 检查服务状态
log_info "检查服务状态"
docker compose ps >> "$RESULTS_DIR/docker_ps.log"
echo "\`\`\`" >> "$REPORT_FILE"
docker compose ps >> "$REPORT_FILE"
echo "\`\`\`" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

# ========================================
# 第4步: Go模块验证
# ========================================

log_info "第4步: Go模块验证"
echo "### 4. Go模块验证" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

if docker exec context-keeper go mod verify 2>&1 | tee "$RESULTS_DIR/go_mod_verify.log"; then
    record_check "Go模块验证" "PASS" "所有模块校验通过"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "Go模块验证" "FAIL" "模块校验失败"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第5步: Go vet静态检查
# ========================================

log_info "第5步: Go vet静态检查"
echo "### 5. Go vet静态检查" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

if docker exec context-keeper go vet ./... 2>&1 | tee "$RESULTS_DIR/go_vet.log"; then
    record_check "Go vet检查" "PASS" "静态检查通过"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "Go vet检查" "FAIL" "静态检查发现问题"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第6步: Go单元测试
# ========================================

log_info "第6步: 运行Go单元测试"
echo "### 6. Go单元测试" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

# 使用-tags http确保HTTP模式编译
if docker exec context-keeper go test -tags http ./... -v -timeout 10m 2>&1 | tee "$RESULTS_DIR/go_test.log"; then
    record_check "Go单元测试" "PASS" "所有测试通过"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "Go单元测试" "FAIL" "部分测试失败"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# 生成测试覆盖率
log_info "生成Go测试覆盖率报告"
if docker exec context-keeper go test -tags http ./... -coverprofile=/tmp/coverage.out -covermode=atomic -timeout 10m 2>&1 > "$RESULTS_DIR/go_coverage.log"; then
    COVERAGE=$(docker exec context-keeper go tool cover -func=/tmp/coverage.out | grep total | awk '{print $3}')
    log_info "Go测试覆盖率: $COVERAGE"
    echo "**测试覆盖率**: $COVERAGE" >> "$REPORT_FILE"
else
    log_warning "无法生成覆盖率报告"
    echo "**测试覆盖率**: 无法生成" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第7步: 健康检查
# ========================================

log_info "第7步: HTTP健康检查"
echo "### 7. HTTP健康检查" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

# 等待服务完全启动
sleep 10

if docker exec context-keeper curl -f http://localhost:8088/health 2>&1 | tee "$RESULTS_DIR/health_check.log"; then
    record_check "健康检查" "PASS" "/health端点返回200"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "健康检查" "FAIL" "/health端点不可达"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第8步: Python冒烟测试 (Fixture模式)
# ========================================

log_info "第8步: Python冒烟测试 (Fixture模式)"
echo "### 8. Python冒烟测试 (Fixture)" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

if docker exec context-keeper python experiments/scripts/smoke_test.py --mode fixture 2>&1 | tee "$RESULTS_DIR/smoke_test_fixture.log"; then
    record_check "冒烟测试(Fixture)" "PASS" "离线测试通过"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "冒烟测试(Fixture)" "FAIL" "离线测试失败"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第9步: Python冒烟测试 (Live模式)
# ========================================

log_info "第9步: Python冒烟测试 (Live模式)"
echo "### 9. Python冒烟测试 (Live)" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

# 设置必要的环境变量
docker exec -e DEMO_AUTH_PASSWORD="${DEMO_AUTH_PASSWORD:-demo123}" context-keeper \
    python experiments/scripts/smoke_test.py --mode live --base-url http://localhost:8088 2>&1 | tee "$RESULTS_DIR/smoke_test_live.log"

if [ $? -eq 0 ]; then
    record_check "冒烟测试(Live)" "PASS" "在线API测试通过"
    echo "✅ **状态**: 通过" >> "$REPORT_FILE"
else
    record_check "冒烟测试(Live)" "FAIL" "在线API测试失败"
    echo "❌ **状态**: 失败" >> "$REPORT_FILE"
fi
echo >> "$REPORT_FILE"

# ========================================
# 第10步: 收集配置指纹
# ========================================

log_info "第10步: 收集配置指纹"
echo "### 10. 配置指纹" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

echo "\`\`\`yaml" >> "$REPORT_FILE"
echo "# Docker镜像信息" >> "$REPORT_FILE"
docker images | grep context-keeper >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

echo "# Go版本" >> "$REPORT_FILE"
docker exec context-keeper go version >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

echo "# Python版本" >> "$REPORT_FILE"
docker exec context-keeper python --version >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

echo "# CGO配置" >> "$REPORT_FILE"
docker exec context-keeper go env CGO_ENABLED >> "$REPORT_FILE"
echo "\`\`\`" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

# ========================================
# 第11步: 收集错误日志
# ========================================

log_info "第11步: 收集容器日志"
echo "### 11. 容器日志" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

# 收集主应用日志
docker logs context-keeper --tail 100 > "$RESULTS_DIR/context-keeper.log" 2>&1
echo "**主应用日志**: 见 \`results/context-keeper.log\`" >> "$REPORT_FILE"

# 收集Qdrant日志
docker logs context-keeper-qdrant --tail 50 > "$RESULTS_DIR/qdrant.log" 2>&1
echo "**Qdrant日志**: 见 \`results/qdrant.log\`" >> "$REPORT_FILE"

# 收集TimescaleDB日志
docker logs context-keeper-timescaledb --tail 50 > "$RESULTS_DIR/timescaledb.log" 2>&1
echo "**TimescaleDB日志**: 见 \`results/timescaledb.log\`" >> "$REPORT_FILE"

# 收集Neo4j日志
docker logs context-keeper-neo4j --tail 50 > "$RESULTS_DIR/neo4j.log" 2>&1
echo "**Neo4j日志**: 见 \`results/neo4j.log\`" >> "$REPORT_FILE"

echo >> "$REPORT_FILE"

# ========================================
# 生成测试总结
# ========================================

echo "---" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"
echo "## 测试总结" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"
echo "| 指标 | 数值 |" >> "$REPORT_FILE"
echo "|------|------|" >> "$REPORT_FILE"
echo "| 总检查项 | $TOTAL_CHECKS |" >> "$REPORT_FILE"
echo "| 通过 | $PASSED_CHECKS |" >> "$REPORT_FILE"
echo "| 失败 | $FAILED_CHECKS |" >> "$REPORT_FILE"
echo "| 警告 | $WARNINGS |" >> "$REPORT_FILE"
echo "| 成功率 | $(awk "BEGIN {printf \"%.1f%%\", ($PASSED_CHECKS/$TOTAL_CHECKS)*100}") |" >> "$REPORT_FILE"
echo >> "$REPORT_FILE"

if [ $FAILED_CHECKS -eq 0 ]; then
    echo "**结论**: ✅ 所有门禁检查通过" >> "$REPORT_FILE"
    GATE_STATUS="PASS"
else
    echo "**结论**: ❌ 部分门禁检查失败，需要修复" >> "$REPORT_FILE"
    GATE_STATUS="FAIL"
fi
echo >> "$REPORT_FILE"

echo "**完成时间**: $(date '+%Y-%m-%d %H:%M:%S')" >> "$REPORT_FILE"

# ========================================
# 输出最终结果
# ========================================

echo
echo "========================================"
echo "门禁检查完成"
echo "========================================"
echo -e "总检查项: ${BLUE}$TOTAL_CHECKS${NC}"
echo -e "通过: ${GREEN}$PASSED_CHECKS${NC}"
echo -e "失败: ${RED}$FAILED_CHECKS${NC}"
echo -e "警告: ${YELLOW}$WARNINGS${NC}"
echo
echo "详细报告: $REPORT_FILE"
echo "结果目录: $RESULTS_DIR"
echo

if [ "$GATE_STATUS" = "PASS" ]; then
    log_success "🎉 Docker门禁检查全部通过!"
    exit 0
else
    log_error "❌ Docker门禁检查失败，请查看报告了解详情"
    exit 1
fi
