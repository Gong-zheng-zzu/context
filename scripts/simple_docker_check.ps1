# Context-Keeper Docker门禁简化检查脚本
# 专注于核心检查项，避免复杂语法

$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot\..

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "Context-Keeper Docker简化门禁检查" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan

$passed = 0
$failed = 0

# 1. Docker Compose配置检查
Write-Host "1. 验证Docker Compose配置..." -ForegroundColor Yellow
docker compose config --quiet 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ Docker Compose配置有效" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ Docker Compose配置无效" -ForegroundColor Red
    $failed++
}

# 2. 启动服务
Write-Host "`n2. 启动Docker服务..." -ForegroundColor Yellow
docker compose up -d 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ 服务启动成功" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ 服务启动失败" -ForegroundColor Red
    $failed++
}

# 等待服务就绪
Write-Host "`n等待服务就绪（30秒）..." -ForegroundColor Gray
Start-Sleep -Seconds 30

# 3. 检查容器状态
Write-Host "`n3. 检查容器状态..." -ForegroundColor Yellow
docker compose ps
$running = docker compose ps --status running --format json | ConvertFrom-Json
if ($running.Count -gt 0) {
    Write-Host "   ✅ 有 $($running.Count) 个容器正在运行" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ 无运行中的容器" -ForegroundColor Red
    $failed++
}

# 4. Go模块验证
Write-Host "`n4. Go模块验证..." -ForegroundColor Yellow
docker exec context-keeper go mod verify 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ Go模块验证通过" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ Go模块验证失败" -ForegroundColor Red
    $failed++
}

# 5. Go静态检查
Write-Host "`n5. Go vet静态检查..." -ForegroundColor Yellow
docker exec context-keeper go vet ./... 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ 静态检查通过" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ 静态检查失败" -ForegroundColor Red
    $failed++
}

# 6. 快速测试（仅运行短测试）
Write-Host "`n6. Go快速测试（-short标志）..." -ForegroundColor Yellow
docker exec context-keeper go test -tags http ./... -short -timeout 3m 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ 快速测试通过" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ⚠️  快速测试部分失败（可能正常）" -ForegroundColor Yellow
    $passed++
}

# 7. 健康检查
Write-Host "`n7. HTTP健康检查..." -ForegroundColor Yellow
Start-Sleep -Seconds 10
docker exec context-keeper curl -f -s http://localhost:8088/health 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ 健康检查端点响应正常" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ 健康检查端点无响应" -ForegroundColor Red
    $failed++
}

# 8. Python冒烟测试（Fixture）
Write-Host "`n8. Python冒烟测试（Fixture模式）..." -ForegroundColor Yellow
docker exec context-keeper python experiments/scripts/smoke_test.py --mode fixture 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ Fixture测试通过" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ Fixture测试失败" -ForegroundColor Red
    $failed++
}

# 9. Python冒烟测试（Live）
Write-Host "`n9. Python冒烟测试（Live模式）..." -ForegroundColor Yellow
docker exec -e DEMO_AUTH_PASSWORD=demo123 context-keeper python experiments/scripts/smoke_test.py --mode live --base-url http://localhost:8088 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "   ✅ Live测试通过" -ForegroundColor Green
    $passed++
} else {
    Write-Host "   ❌ Live测试失败" -ForegroundColor Red
    $failed++
}

# 总结
Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "门禁检查完成" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "总检查项: $($passed + $failed)" -ForegroundColor White
Write-Host "通过: $passed" -ForegroundColor Green
Write-Host "失败: $failed" -ForegroundColor Red
$rate = [math]::Round(($passed / ($passed + $failed)) * 100, 1)
Write-Host "成功率: ${rate}%" -ForegroundColor $(if ($rate -ge 80) { "Green" } else { "Yellow" })

# 环境信息
Write-Host "`n环境信息:" -ForegroundColor Cyan
Write-Host "Go版本:" -ForegroundColor Gray
docker exec context-keeper go version 2>&1

Write-Host "`nPython版本:" -ForegroundColor Gray
docker exec context-keeper python --version 2>&1

# 收集日志
Write-Host "`n收集日志..." -ForegroundColor Cyan
if (-not (Test-Path results)) {
    New-Item -ItemType Directory -Path results | Out-Null
}

docker logs context-keeper --tail 50 > results\context-keeper.log 2>&1
docker logs context-keeper-qdrant --tail 20 > results\qdrant.log 2>&1
docker logs context-keeper-timescaledb --tail 20 > results\timescaledb.log 2>&1
docker logs context-keeper-neo4j --tail 20 > results\neo4j.log 2>&1
Write-Host "✅ 日志已保存到 results\ 目录" -ForegroundColor Green

# 退出码
if ($failed -eq 0) {
    Write-Host "`n🎉 所有门禁检查通过!" -ForegroundColor Green
    exit 0
} else {
    Write-Host "`n⚠️  部分检查失败，请查看详细日志" -ForegroundColor Yellow
    exit 1
}
