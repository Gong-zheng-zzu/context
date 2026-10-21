#!/bin/bash
# Docker环境全量测试脚本
# 用于在Linux容器内运行所有Go测试

set -e

echo "========================================"
echo "Context-Keeper Docker测试套件"
echo "========================================"
echo

# 颜色定义
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 测试结果统计
PASSED=0
FAILED=0
SKIPPED=0

# 函数: 运行测试模块
run_test_module() {
    local module=$1
    local description=$2

    echo -e "${YELLOW}[测试]${NC} $description"
    echo "模块: $module"

    if go test $module -timeout 5m -v 2>&1 | tee /tmp/test_${module//\//_}.log; then
        echo -e "${GREEN}✅ PASSED${NC}: $description"
        ((PASSED++))
    else
        echo -e "${RED}❌ FAILED${NC}: $description"
        ((FAILED++))
    fi
    echo
}

# 1. 安全模块测试
echo "================================================"
echo "阶段1: 安全模块测试"
echo "================================================"
run_test_module "./internal/security" "安全检测引擎(ASDF+CASIA+PCCM-S)"

# 2. 多模态模块测试
echo "================================================"
echo "阶段2: 多模态处理测试"
echo "================================================"
run_test_module "./internal/multimodal/audio" "音频隐私分析"
run_test_module "./internal/multimodal/vision" "图像反取证"

# 3. 因果推理模块测试
echo "================================================"
echo "阶段3: 因果推理测试"
echo "================================================"
run_test_module "./internal/engines/causal_reasoning" "PMI语料与中介推断"

# 4. 服务层测试 (需要CGO)
echo "================================================"
echo "阶段4: 服务层测试"
echo "================================================"
run_test_module "./internal/services" "记忆管理与删除服务"

# 5. API层测试
echo "================================================"
echo "阶段5: API层测试"
echo "================================================"
run_test_module "./internal/api" "HTTP处理器与路由"

# 6. 存储引擎测试
echo "================================================"
echo "阶段6: 存储引擎测试"
echo "================================================"
run_test_module "./internal/engines/multi_dimensional_retrieval/timeline" "时间线引擎(TimescaleDB)"
run_test_module "./internal/engines/multi_dimensional_retrieval/knowledge" "知识图谱引擎(Neo4j)"
run_test_module "./pkg/vectorstore" "向量库接口(Qdrant)"

# 7. 工具模块测试
echo "================================================"
echo "阶段7: 工具模块测试"
echo "================================================"
run_test_module "./internal/utils" "工具函数"
run_test_module "./internal/auth" "认证模块"
run_test_module "./internal/cryptoutil" "加密工具"

# 8. 生成测试覆盖率报告
echo "================================================"
echo "生成覆盖率报告"
echo "================================================"
echo "运行全量测试并收集覆盖率..."
go test ./... -coverprofile=/tmp/coverage.out -covermode=atomic -timeout 10m

echo "生成HTML报告..."
go tool cover -html=/tmp/coverage.out -o /tmp/coverage.html

echo "计算覆盖率..."
COVERAGE=$(go tool cover -func=/tmp/coverage.out | grep total | awk '{print $3}')
echo -e "${GREEN}总体覆盖率: $COVERAGE${NC}"

# 9. 测试总结
echo
echo "========================================"
echo "测试总结"
echo "========================================"
echo -e "${GREEN}✅ 通过: $PASSED${NC}"
echo -e "${RED}❌ 失败: $FAILED${NC}"
echo -e "${YELLOW}⏭️  跳过: $SKIPPED${NC}"
echo -e "总体覆盖率: ${GREEN}$COVERAGE${NC}"
echo

# 10. 导出测试报告
echo "导出测试报告..."
cat > /tmp/test_summary.json <<EOF
{
  "timestamp": "$(date -Iseconds)",
  "environment": "docker",
  "passed": $PASSED,
  "failed": $FAILED,
  "skipped": $SKIPPED,
  "coverage": "$COVERAGE",
  "test_modules": [
    "security",
    "multimodal/audio",
    "multimodal/vision",
    "causal_reasoning",
    "services",
    "api",
    "timeline",
    "knowledge",
    "vectorstore"
  ]
}
EOF

echo "测试报告已保存到: /tmp/test_summary.json"
echo "覆盖率报告已保存到: /tmp/coverage.html"
echo

# 返回退出码
if [ $FAILED -gt 0 ]; then
    echo -e "${RED}测试失败! 请检查日志.${NC}"
    exit 1
else
    echo -e "${GREEN}所有测试通过!${NC}"
    exit 0
fi
