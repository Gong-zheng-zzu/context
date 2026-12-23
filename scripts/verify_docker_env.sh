#!/bin/bash
# Docker环境配置验证脚本
# 用于验证CGO和环境配置是否正确

set -e

echo "========================================"
echo "Context-Keeper Docker环境配置验证"
echo "========================================"
echo

# 颜色定义
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# 1. 验证Go环境
echo -e "${BLUE}[1/6] Go环境检查${NC}"
echo "Go版本:"
go version

echo -e "\nGo环境变量:"
go env | grep -E "GOOS|GOARCH|CGO_ENABLED|GOPATH|GOROOT"

# 2. 验证CGO配置
echo -e "\n${BLUE}[2/6] CGO配置验证${NC}"
CGO_STATUS=$(go env CGO_ENABLED)
if [ "$CGO_STATUS" = "0" ]; then
    echo -e "${GREEN}✅ CGO_ENABLED=0 (推荐配置)${NC}"
else
    echo -e "${YELLOW}⚠️  CGO_ENABLED=$CGO_STATUS (可能导致编译问题)${NC}"
fi

# 3. 验证Go模块
echo -e "\n${BLUE}[3/6] Go模块验证${NC}"
if go mod verify; then
    echo -e "${GREEN}✅ Go模块验证通过${NC}"
else
    echo -e "${RED}❌ Go模块验证失败${NC}"
    exit 1
fi

# 4. 验证Python环境
echo -e "\n${BLUE}[4/6] Python环境检查${NC}"
echo "Python版本:"
python --version

echo -e "\nPython路径:"
which python

# 5. 验证关键依赖
echo -e "\n${BLUE}[5/6] 关键依赖检查${NC}"
echo "Tesseract OCR:"
if command -v tesseract &> /dev/null; then
    tesseract --version | head -1
    echo -e "${GREEN}✅ Tesseract已安装${NC}"
else
    echo -e "${YELLOW}⚠️  Tesseract未安装${NC}"
fi

echo -e "\ncurl:"
if command -v curl &> /dev/null; then
    curl --version | head -1
    echo -e "${GREEN}✅ curl已安装${NC}"
else
    echo -e "${RED}❌ curl未安装${NC}"
fi

# 6. 验证构建标签
echo -e "\n${BLUE}[6/6] 构建标签验证${NC}"
echo "测试http标签编译:"
if go list -tags http ./cmd/server > /dev/null 2>&1; then
    echo -e "${GREEN}✅ http标签支持正常${NC}"
else
    echo -e "${RED}❌ http标签编译失败${NC}"
fi

echo "测试stdio标签编译:"
if go list -tags stdio ./cmd/server > /dev/null 2>&1; then
    echo -e "${GREEN}✅ stdio标签支持正常${NC}"
else
    echo -e "${YELLOW}⚠️  stdio标签编译失败（可选）${NC}"
fi

# 7. 汇总报告
echo -e "\n========================================"
echo -e "${GREEN}配置验证完成${NC}"
echo "========================================"
echo -e "CGO状态: $(go env CGO_ENABLED)"
echo -e "Go版本: $(go version | awk '{print $3}')"
echo -e "Python版本: $(python --version 2>&1 | awk '{print $2}')"
echo "========================================"
