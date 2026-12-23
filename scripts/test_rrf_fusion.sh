#!/bin/bash
# RRF三路融合测试脚本
# 用途：验证BM25、Vector、Knowledge三路检索是否正确融合

set -e

API_BASE="http://localhost:8088/api/v1"
AUTH_TOKEN="${AUTH_TOKEN:-test_token}"
USER_ID="test_user_rrf"

echo "🧪 RRF三路融合测试"
echo "===================="
echo ""

# 1. 添加测试文档
echo "📝 步骤1：添加测试文档"
echo "---"

# 文档1：医疗场景 - 包含精确关键词"高血压"
DOC1_RESPONSE=$(curl -s -X POST "${API_BASE}/context/add" \
  -H "Authorization: Bearer ${AUTH_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "'"${USER_ID}"'",
    "content": "患者张三，男，65岁，患有高血压10年，目前服用降压药物，血压控制在140/90 mmHg。",
    "metadata": {
      "title": "患者张三病历",
      "category": "medical",
      "keywords": "高血压,降压药,血压监测"
    }
  }')

echo "✅ 文档1已添加"
echo "${DOC1_RESPONSE}" | jq -r '.memory_id // .id // "unknown"'
echo ""

# 文档2：医疗场景 - 语义相关但不含精确关键词
DOC2_RESPONSE=$(curl -s -X POST "${API_BASE}/context/add" \
  -H "Authorization: Bearer ${AUTH_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "'"${USER_ID}"'",
    "content": "今天复查结果显示血液循环系统功能良好，心脏收缩压和舒张压指标在正常范围内。",
    "metadata": {
      "title": "复查报告",
      "category": "medical",
      "type": "检查报告"
    }
  }')

echo "✅ 文档2已添加"
echo "${DOC2_RESPONSE}" | jq -r '.memory_id // .id // "unknown"'
echo ""

# 文档3：医疗场景 - 时间线相关
DOC3_RESPONSE=$(curl -s -X POST "${API_BASE}/context/add" \
  -H "Authorization: Bearer ${AUTH_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "'"${USER_ID}"'",
    "content": "2024年1月15日：患者血压测量值 145/92 mmHg，略高于目标值，建议调整用药剂量。",
    "metadata": {
      "title": "血压监测记录",
      "category": "medical",
      "date": "2024-01-15"
    }
  }')

echo "✅ 文档3已添加"
echo "${DOC3_RESPONSE}" | jq -r '.memory_id // .id // "unknown"'
echo ""

# 等待索引更新
echo "⏳ 等待2秒，让BM25索引和向量索引完成同步..."
sleep 2
echo ""

# 2. 测试查询 - 应该触发三路融合
echo "🔍 步骤2：执行检索查询"
echo "---"
echo "查询: '患者高血压情况'"
echo ""

RETRIEVE_RESPONSE=$(curl -s -X POST "${API_BASE}/context/retrieve" \
  -H "Authorization: Bearer ${AUTH_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "'"${USER_ID}"'",
    "query": "患者高血压情况",
    "top_k": 5
  }')

echo "${RETRIEVE_RESPONSE}" | jq '.'
echo ""

# 3. 验证融合模式
echo "📊 步骤3：分析检索结果"
echo "---"

FUSION_MODE=$(echo "${RETRIEVE_RESPONSE}" | jq -r '.retrieval_metadata.fusion_mode // .fusion_mode // "unknown"')
ACTIVE_SOURCES=$(echo "${RETRIEVE_RESPONSE}" | jq -r '.retrieval_metadata.active_sources // .active_sources // []' | jq -r 'join(", ")')
EMPTY_SOURCES=$(echo "${RETRIEVE_RESPONSE}" | jq -r '.retrieval_metadata.empty_sources // .empty_sources // []' | jq -r 'join(", ")')

echo "融合模式: ${FUSION_MODE}"
echo "活跃来源: ${ACTIVE_SOURCES}"
echo "空来源: ${EMPTY_SOURCES}"
echo ""

# 判断测试结果
if [[ "${FUSION_MODE}" == "vector_only_fallback" ]]; then
    echo "❌ 测试失败：仍然返回vector_only_fallback"
    echo "   BM25索引可能未正确更新"
    exit 1
elif [[ "${FUSION_MODE}" =~ ^rrf_[2-3]_sources$ ]]; then
    echo "✅ 测试成功：RRF多源融合工作正常！"
    echo "   融合了 ${ACTIVE_SOURCES} 等来源"
    exit 0
else
    echo "⚠️  测试结果不确定：融合模式=${FUSION_MODE}"
    exit 2
fi
