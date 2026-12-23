# Docker门禁问题诊断脚本
# 用于快速诊断和修复常见问题

param(
    [switch]$Full,
    [switch]$ShowLogs,
    [switch]$FixPermissions
)

$ErrorActionPreference = "Continue"

function Write-Header {
    param([string]$Text)
    Write-Host "`n========================================" -ForegroundColor Cyan
    Write-Host $Text -ForegroundColor Cyan
    Write-Host "========================================`n" -ForegroundColor Cyan
}

function Write-Section {
    param([string]$Text)
    Write-Host "`n--- $Text ---" -ForegroundColor Yellow
}

Set-Location $PSScriptRoot\..

Write-Header "Context-Keeper Docker门禁诊断工具"

# 1. 检查Docker环境
Write-Section "Docker环境检查"
Write-Host "Docker版本:" -ForegroundColor Gray
docker --version
Write-Host "`nDocker Compose版本:" -ForegroundColor Gray
docker compose version

# 2. 检查容器状态
Write-Section "容器状态"
docker compose ps

# 3. 检查镜像
Write-Section "Docker镜像"
docker images | Select-String -Pattern "context-keeper|qdrant|timescale|neo4j"

# 4. 检查网络
Write-Section "Docker网络"
docker network ls | Select-String "context-keeper"

# 5. 检查数据卷
Write-Section "Docker数据卷"
docker volume ls | Select-String "context-keeper"

# 6. 健康检查详情
Write-Section "容器健康状态"
$containers = @("context-keeper", "context-keeper-qdrant", "context-keeper-timescaledb", "context-keeper-neo4j")
foreach ($container in $containers) {
    $health = docker inspect --format='{{.State.Health.Status}}' $container 2>$null
    if ($health) {
        $color = switch ($health) {
            "healthy" { "Green" }
            "unhealthy" { "Red" }
            default { "Yellow" }
        }
        Write-Host "${container}: " -NoNewline
        Write-Host $health -ForegroundColor $color
    } else {
        Write-Host "${container}: " -NoNewline
        Write-Host "容器不存在或无健康检查" -ForegroundColor Gray
    }
}

# 7. 端口绑定检查
Write-Section "端口绑定状态"
$ports = @(6333, 5432, 7474, 7687, 8088)
foreach ($port in $ports) {
    $result = docker ps --format "table {{.Names}}\t{{.Ports}}" | Select-String ":$port"
    if ($result) {
        Write-Host "端口 ${port}: " -NoNewline -ForegroundColor Gray
        Write-Host "已绑定" -ForegroundColor Green
    } else {
        Write-Host "端口 ${port}: " -NoNewline -ForegroundColor Gray
        Write-Host "未绑定" -ForegroundColor Yellow
    }
}

# 8. 检查环境变量
Write-Section "关键环境变量"
if (Test-Path "config\.env") {
    Write-Host "✅ config\.env 文件存在" -ForegroundColor Green
    if ($Full) {
        Write-Host "`n文件内容（脱敏）:" -ForegroundColor Gray
        Get-Content "config\.env" | Where-Object { $_ -notmatch "PASSWORD|SECRET|TOKEN" } | ForEach-Object {
            if ($_ -match "=") {
                Write-Host "  $_" -ForegroundColor Gray
            }
        }
    }
} else {
    Write-Host "❌ config\.env 文件不存在" -ForegroundColor Red
}

# 9. 检查Go环境（容器内）
Write-Section "容器内Go环境"
$goEnv = docker exec context-keeper go env 2>&1
if ($LASTEXITCODE -eq 0) {
    $goEnv | Select-String -Pattern "CGO_ENABLED|GOOS|GOARCH"
} else {
    Write-Host "❌ 无法访问容器或Go环境" -ForegroundColor Red
}

# 10. 快速测试
Write-Section "快速功能测试"

# 测试健康端点
Write-Host "测试 /health 端点..." -ForegroundColor Gray
$health = docker exec context-keeper curl -s http://localhost:8088/health 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "✅ 健康检查端点响应正常" -ForegroundColor Green
    if ($Full) {
        Write-Host "  响应: $health" -ForegroundColor Gray
    }
} else {
    Write-Host "❌ 健康检查端点无响应" -ForegroundColor Red
}

# 测试Go编译
Write-Host "`n测试Go编译..." -ForegroundColor Gray
docker exec context-keeper go version 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "✅ Go环境正常" -ForegroundColor Green
} else {
    Write-Host "❌ Go环境异常" -ForegroundColor Red
}

# 11. 日志摘要
if ($ShowLogs) {
    Write-Section "最近的容器日志"

    Write-Host "`nContext-Keeper日志（最后20行）:" -ForegroundColor Gray
    docker logs context-keeper --tail 20 2>&1

    Write-Host "`nQdrant日志（最后10行）:" -ForegroundColor Gray
    docker logs context-keeper-qdrant --tail 10 2>&1

    Write-Host "`nTimescaleDB日志（最后10行）:" -ForegroundColor Gray
    docker logs context-keeper-timescaledb --tail 10 2>&1

    Write-Host "`nNeo4j日志（最后10行）:" -ForegroundColor Gray
    docker logs context-keeper-neo4j --tail 10 2>&1
}

# 12. 常见问题检查
Write-Section "常见问题诊断"

# 检查CGO配置
$cgo = docker exec context-keeper go env CGO_ENABLED 2>$null
if ($cgo -eq "0") {
    Write-Host "✅ CGO_ENABLED=0 (推荐配置)" -ForegroundColor Green
} elseif ($cgo -eq "1") {
    Write-Host "⚠️  CGO_ENABLED=1 (可能导致编译问题)" -ForegroundColor Yellow
    Write-Host "   建议: 在Dockerfile中设置 ENV CGO_ENABLED=0" -ForegroundColor Gray
} else {
    Write-Host "❌ 无法检测CGO配置" -ForegroundColor Red
}

# 检查磁盘空间
Write-Host "`n检查磁盘空间..." -ForegroundColor Gray
$diskSpace = docker system df
if ($diskSpace -match "RECLAIMABLE") {
    Write-Host "磁盘使用情况:" -ForegroundColor Gray
    $diskSpace
}

# 检查Docker Compose配置
Write-Host "`n检查Docker Compose配置..." -ForegroundColor Gray
docker compose config --quiet 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "✅ Docker Compose配置有效" -ForegroundColor Green
} else {
    Write-Host "❌ Docker Compose配置无效" -ForegroundColor Red
    Write-Host "   运行: docker compose config 查看详细错误" -ForegroundColor Gray
}

# 13. 修复建议
Write-Section "修复建议"

$issues = @()

# 检查是否有容器未运行
$runningContainers = docker compose ps --format json | ConvertFrom-Json
$stoppedCount = ($runningContainers | Where-Object { $_.State -ne "running" }).Count
if ($stoppedCount -gt 0) {
    $issues += "有 $stoppedCount 个容器未运行"
    Write-Host "问题: 有容器未正常运行" -ForegroundColor Yellow
    Write-Host "  修复: docker compose up -d" -ForegroundColor Gray
}

# 检查是否有不健康的容器
$unhealthy = docker ps --filter "health=unhealthy" --format "{{.Names}}"
if ($unhealthy) {
    $issues += "有容器健康检查失败: $unhealthy"
    Write-Host "问题: 容器健康检查失败" -ForegroundColor Yellow
    Write-Host "  修复: docker compose restart $unhealthy" -ForegroundColor Gray
}

# 检查日志中的错误
$errorLogs = docker logs context-keeper --tail 50 2>&1 | Select-String -Pattern "ERROR|FATAL|panic"
if ($errorLogs) {
    $issues += "发现错误日志"
    Write-Host "问题: 容器日志中有错误" -ForegroundColor Yellow
    Write-Host "  查看: docker logs context-keeper | Select-String ERROR" -ForegroundColor Gray
}

if ($issues.Count -eq 0) {
    Write-Host "✅ 未发现明显问题" -ForegroundColor Green
}

# 14. 权限修复（可选）
if ($FixPermissions) {
    Write-Section "修复目录权限"
    Write-Host "尝试修复data目录权限..." -ForegroundColor Gray
    docker exec context-keeper chown -R appuser:appgroup /app/data 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "✅ 权限修复成功" -ForegroundColor Green
    } else {
        Write-Host "❌ 权限修复失败" -ForegroundColor Red
    }
}

# 15. 汇总报告
Write-Header "诊断完成"

Write-Host "快速操作命令:" -ForegroundColor Cyan
Write-Host "  重启所有服务:     docker compose restart" -ForegroundColor Gray
Write-Host "  重建并启动:       docker compose up -d --build" -ForegroundColor Gray
Write-Host "  查看实时日志:     docker compose logs -f" -ForegroundColor Gray
Write-Host "  进入主容器:       docker exec -it context-keeper sh" -ForegroundColor Gray
Write-Host "  清理并重建:       docker compose down && docker compose up -d --build" -ForegroundColor Gray
Write-Host "`n运行完整诊断:       .\scripts\diagnose_docker.ps1 -Full -ShowLogs" -ForegroundColor Cyan

if ($issues.Count -gt 0) {
    Write-Host "`n⚠️  发现 $($issues.Count) 个潜在问题，请根据上述建议修复" -ForegroundColor Yellow
} else {
    Write-Host "`n✅ 系统状态良好" -ForegroundColor Green
}
