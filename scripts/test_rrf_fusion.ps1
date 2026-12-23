# RRF三路融合测试脚本 (PowerShell版本)
# 用途：验证BM25、Vector、Knowledge三路检索是否正确融合

$ErrorActionPreference = "Stop"

$API_BASE = "http://localhost:8088/api/v1"
$AUTH_TOKEN = if ($env:AUTH_TOKEN) { $env:AUTH_TOKEN } else { "test_token" }
$USER_ID = "test_user_rrf"

Write-Host "🧪 RRF三路融合测试" -ForegroundColor Cyan
Write-Host "====================" -ForegroundColor Cyan
Write-Host ""

# 1. 添加测试文档
Write-Host "📝 步骤1：添加测试文档" -ForegroundColor Yellow
Write-Host "---"

# 文档1：医疗场景 - 包含精确关键词"高血压"
$doc1Body = @{
    user_id = $USER_ID
    content = "患者张三，男，65岁，患有高血压10年，目前服用降压药物，血压控制在140/90 mmHg。"
    metadata = @{
        title = "患者张三病历"
        category = "medical"
        keywords = "高血压,降压药,血压监测"
    }
} | ConvertTo-Json -Depth 3

try {
    $doc1Response = Invoke-RestMethod -Uri "$API_BASE/context/add" `
        -Method Post `
        -Headers @{ "Authorization" = "Bearer $AUTH_TOKEN" } `
        -ContentType "application/json" `
        -Body $doc1Body

    Write-Host "✅ 文档1已添加" -ForegroundColor Green
    Write-Host "ID: $($doc1Response.memory_id ?? $doc1Response.id ?? 'unknown')"
} catch {
    Write-Host "❌ 文档1添加失败: $_" -ForegroundColor Red
}
Write-Host ""

# 文档2：医疗场景 - 语义相关但不含精确关键词
$doc2Body = @{
    user_id = $USER_ID
    content = "今天复查结果显示血液循环系统功能良好，心脏收缩压和舒张压指标在正常范围内。"
    metadata = @{
        title = "复查报告"
        category = "medical"
        type = "检查报告"
    }
} | ConvertTo-Json -Depth 3

try {
    $doc2Response = Invoke-RestMethod -Uri "$API_BASE/context/add" `
        -Method Post `
        -Headers @{ "Authorization" = "Bearer $AUTH_TOKEN" } `
        -ContentType "application/json" `
        -Body $doc2Body

    Write-Host "✅ 文档2已添加" -ForegroundColor Green
    Write-Host "ID: $($doc2Response.memory_id ?? $doc2Response.id ?? 'unknown')"
} catch {
    Write-Host "❌ 文档2添加失败: $_" -ForegroundColor Red
}
Write-Host ""

# 文档3：医疗场景 - 时间线相关
$doc3Body = @{
    user_id = $USER_ID
    content = "2024年1月15日：患者血压测量值 145/92 mmHg，略高于目标值，建议调整用药剂量。"
    metadata = @{
        title = "血压监测记录"
        category = "medical"
        date = "2024-01-15"
    }
} | ConvertTo-Json -Depth 3

try {
    $doc3Response = Invoke-RestMethod -Uri "$API_BASE/context/add" `
        -Method Post `
        -Headers @{ "Authorization" = "Bearer $AUTH_TOKEN" } `
        -ContentType "application/json" `
        -Body $doc3Body

    Write-Host "✅ 文档3已添加" -ForegroundColor Green
    Write-Host "ID: $($doc3Response.memory_id ?? $doc3Response.id ?? 'unknown')"
} catch {
    Write-Host "❌ 文档3添加失败: $_" -ForegroundColor Red
}
Write-Host ""

# 等待索引更新
Write-Host "⏳ 等待2秒，让BM25索引和向量索引完成同步..." -ForegroundColor Yellow
Start-Sleep -Seconds 2
Write-Host ""

# 2. 测试查询 - 应该触发三路融合
Write-Host "🔍 步骤2：执行检索查询" -ForegroundColor Yellow
Write-Host "---"
Write-Host "查询: '患者高血压情况'"
Write-Host ""

$retrieveBody = @{
    user_id = $USER_ID
    query = "患者高血压情况"
    top_k = 5
} | ConvertTo-Json

try {
    $retrieveResponse = Invoke-RestMethod -Uri "$API_BASE/context/retrieve" `
        -Method Post `
        -Headers @{ "Authorization" = "Bearer $AUTH_TOKEN" } `
        -ContentType "application/json" `
        -Body $retrieveBody

    $retrieveResponse | ConvertTo-Json -Depth 10 | Write-Host
    Write-Host ""

    # 3. 验证融合模式
    Write-Host "📊 步骤3：分析检索结果" -ForegroundColor Yellow
    Write-Host "---"

    $fusionMode = $retrieveResponse.retrieval_metadata.fusion_mode ?? $retrieveResponse.fusion_mode ?? "unknown"
    $activeSources = $retrieveResponse.retrieval_metadata.active_sources ?? $retrieveResponse.active_sources ?? @()
    $emptySources = $retrieveResponse.retrieval_metadata.empty_sources ?? $retrieveResponse.empty_sources ?? @()

    Write-Host "融合模式: $fusionMode"
    Write-Host "活跃来源: $($activeSources -join ', ')"
    Write-Host "空来源: $($emptySources -join ', ')"
    Write-Host ""

    # 判断测试结果
    if ($fusionMode -eq "vector_only_fallback") {
        Write-Host "❌ 测试失败：仍然返回vector_only_fallback" -ForegroundColor Red
        Write-Host "   BM25索引可能未正确更新"
        exit 1
    } elseif ($fusionMode -match "^rrf_[2-3]_sources$") {
        Write-Host "✅ 测试成功：RRF多源融合工作正常！" -ForegroundColor Green
        Write-Host "   融合了 $($activeSources -join ', ') 等来源"
        exit 0
    } else {
        Write-Host "⚠️  测试结果不确定：融合模式=$fusionMode" -ForegroundColor Yellow
        exit 2
    }
} catch {
    Write-Host "❌ 查询失败: $_" -ForegroundColor Red
    Write-Host $_.Exception.Message
    exit 1
}
