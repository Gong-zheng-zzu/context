# Quick Docker Gate Check - PowerShell版本
# 用于Windows环境快速验证Docker门禁

param(
    [switch]$SkipBuild,
    [switch]$Verbose
)

$ErrorActionPreference = "Continue"

# 颜色函数
function Write-Success { Write-Host "✅ $args" -ForegroundColor Green }
function Write-Failure { Write-Host "❌ $args" -ForegroundColor Red }
function Write-Info { Write-Host "ℹ️  $args" -ForegroundColor Cyan }
function Write-Warning { Write-Host "⚠️  $args" -ForegroundColor Yellow }

# 统计变量
$script:TotalChecks = 0
$script:PassedChecks = 0
$script:FailedChecks = 0

function Test-Step {
    param(
        [string]$Name,
        [scriptblock]$Action
    )

    $script:TotalChecks++
    Write-Info "检查: $Name"

    try {
        $result = & $Action
        if ($LASTEXITCODE -eq 0 -or $result) {
            $script:PassedChecks++
            Write-Success "$Name - 通过"
            return $true
        } else {
            $script:FailedChecks++
            Write-Failure "$Name - 失败"
            return $false
        }
    } catch {
        $script:FailedChecks++
        Write-Failure "$Name - 异常: $_"
        return $false
    }
}

# 切换到项目根目录
Set-Location $PSScriptRoot\..

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "Context-Keeper Docker快速门禁检查" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan

# 1. 验证Docker Compose配置
Test-Step "Docker Compose配置验证" {
    docker compose config --quiet
    return $LASTEXITCODE -eq 0
}

# 2. 构建镜像（可选）
if (-not $SkipBuild) {
    Write-Info "构建Docker镜像..."
    docker compose build context-keeper 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Success "镜像构建成功"
        $script:PassedChecks++
    } else {
        Write-Failure "镜像构建失败"
        $script:FailedChecks++
    }
    $script:TotalChecks++
}

# 3. 启动服务
Test-Step "启动Docker服务" {
    docker compose up -d 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}

# 等待服务启动
Write-Info "等待服务启动（30秒）..."
Start-Sleep -Seconds 30

# 4. 检查服务状态
Write-Info "检查服务状态:"
docker compose ps

# 5. 验证Go模块
Test-Step "Go模块验证" {
    docker exec context-keeper go mod verify 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}

# 6. Go vet检查
Test-Step "Go vet静态检查" {
    docker exec context-keeper go vet ./... 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}

# 7. Go单元测试（简化版）
Write-Info "运行Go单元测试（这可能需要几分钟）..."
$testResult = docker exec context-keeper go test -tags http ./... -short -timeout 5m 2>&1
if ($LASTEXITCODE -eq 0) {
    $script:PassedChecks++
    Write-Success "Go单元测试 - 通过"
} else {
    $script:FailedChecks++
    Write-Failure "Go单元测试 - 失败"
    if ($Verbose) {
        Write-Warning "测试输出:"
        $testResult | Select-Object -Last 20
    }
}
$script:TotalChecks++

# 8. 健康检查
Write-Info "等待HTTP服务就绪（10秒）..."
Start-Sleep -Seconds 10

Test-Step "HTTP健康检查" {
    $response = docker exec context-keeper curl -f -s http://localhost:8088/health 2>&1
    return $LASTEXITCODE -eq 0
}

# 9. Python冒烟测试（Fixture）
Test-Step "Python冒烟测试（Fixture）" {
    docker exec context-keeper python experiments/scripts/smoke_test.py --mode fixture 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}

# 10. Python冒烟测试（Live）
Test-Step "Python冒烟测试（Live）" {
    $env:DEMO_AUTH_PASSWORD = "demo123"
    docker exec -e DEMO_AUTH_PASSWORD=demo123 context-keeper python experiments/scripts/smoke_test.py --mode live --base-url http://localhost:8088 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}

# 生成总结
Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "门禁检查完成" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "总检查项: $($script:TotalChecks)" -ForegroundColor White
Write-Host "通过: $($script:PassedChecks)" -ForegroundColor Green
Write-Host "失败: $($script:FailedChecks)" -ForegroundColor Red
$successRate = [math]::Round(($script:PassedChecks / $script:TotalChecks) * 100, 1)
Write-Host "成功率: ${successRate}%" -ForegroundColor $(if ($successRate -ge 80) { "Green" } else { "Yellow" })

# 导出环境信息
Write-Info "`n环境信息:"
Write-Host "Docker镜像:" -ForegroundColor Gray
docker images | Select-String "context-keeper"

Write-Host "`nGo版本:" -ForegroundColor Gray
docker exec context-keeper go version

Write-Host "`nPython版本:" -ForegroundColor Gray
docker exec context-keeper python --version

# 收集日志
Write-Info "`n收集容器日志..."
docker logs context-keeper --tail 50 > results\context-keeper.log 2>&1
docker logs context-keeper-qdrant --tail 20 > results\qdrant.log 2>&1
docker logs context-keeper-timescaledb --tail 20 > results\timescaledb.log 2>&1
docker logs context-keeper-neo4j --tail 20 > results\neo4j.log 2>&1
Write-Success "日志已保存到 results\ 目录"

# 返回退出码
if ($script:FailedChecks -eq 0) {
    Write-Success "`n🎉 所有门禁检查通过!"
    exit 0
} else {
    Write-Failure "`n部分检查失败，请查看详细输出"
    exit 1
}
