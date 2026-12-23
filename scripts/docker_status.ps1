# Docker状态实时监控
# 用于快速检查Docker环境和服务状态

param(
    [switch]$Watch,
    [int]$Interval = 5
)

function Get-DockerStatus {
    Clear-Host
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

    Write-Host "========================================" -ForegroundColor Cyan
    Write-Host "Context-Keeper Docker状态监控" -ForegroundColor Cyan
    Write-Host "时间: $timestamp" -ForegroundColor Gray
    Write-Host "========================================`n" -ForegroundColor Cyan

    # 1. 容器状态
    Write-Host "📦 容器状态:" -ForegroundColor Yellow
    $containers = docker ps -a --filter "name=context-keeper" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
    if ($containers) {
        $containers | ForEach-Object {
            if ($_ -match "Up") {
                Write-Host "  $_" -ForegroundColor Green
            } elseif ($_ -match "Exited") {
                Write-Host "  $_" -ForegroundColor Red
            } else {
                Write-Host "  $_" -ForegroundColor Gray
            }
        }
    } else {
        Write-Host "  无运行的容器" -ForegroundColor Gray
    }

    # 2. 健康状态
    Write-Host "`n💊 健康检查:" -ForegroundColor Yellow
    $healthChecks = @{
        "context-keeper" = "主应用"
        "context-keeper-qdrant" = "Qdrant"
        "context-keeper-timescaledb" = "TimescaleDB"
        "context-keeper-neo4j" = "Neo4j"
    }

    foreach ($container in $healthChecks.Keys) {
        $name = $healthChecks[$container]
        $health = docker inspect --format='{{.State.Health.Status}}' $container 2>$null
        if ($health) {
            $symbol = switch ($health) {
                "healthy" { "✅"; $color = "Green" }
                "unhealthy" { "❌"; $color = "Red" }
                "starting" { "🔄"; $color = "Yellow" }
                default { "⚠️"; $color = "Yellow" }
            }
            Write-Host "  ${symbol} ${name}: " -NoNewline
            Write-Host $health -ForegroundColor $color
        } else {
            Write-Host "  ⭕ ${name}: " -NoNewline
            Write-Host "不存在" -ForegroundColor Gray
        }
    }

    # 3. 资源使用
    Write-Host "`n📊 资源使用:" -ForegroundColor Yellow
    $stats = docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}" | Select-Object -Skip 1
    if ($stats) {
        $stats | ForEach-Object {
            if ($_ -match "context-keeper") {
                Write-Host "  $_" -ForegroundColor Cyan
            }
        }
    }

    # 4. 端口监听
    Write-Host "`n🔌 端口状态:" -ForegroundColor Yellow
    $ports = @{
        8088 = "主应用HTTP"
        6333 = "Qdrant"
        5432 = "TimescaleDB"
        7474 = "Neo4j HTTP"
        7687 = "Neo4j Bolt"
    }

    foreach ($port in $ports.Keys) {
        $name = $ports[$port]
        $listening = netstat -ano | Select-String ":$port\s" | Select-Object -First 1
        if ($listening) {
            Write-Host "  ✅ $port - $name" -ForegroundColor Green
        } else {
            Write-Host "  ❌ $port - $name" -ForegroundColor Red
        }
    }

    # 5. 最近错误（如果有）
    $errors = docker logs context-keeper --since 1m 2>&1 | Select-String -Pattern "ERROR|FATAL|panic" | Select-Object -First 5
    if ($errors) {
        Write-Host "`n⚠️  最近错误（1分钟内）:" -ForegroundColor Red
        $errors | ForEach-Object {
            Write-Host "  $_" -ForegroundColor Red
        }
    }

    # 6. 快速操作提示
    Write-Host "`n🔧 快速操作:" -ForegroundColor Cyan
    Write-Host "  重启:   docker compose restart" -ForegroundColor Gray
    Write-Host "  日志:   docker logs context-keeper -f" -ForegroundColor Gray
    Write-Host "  进入:   docker exec -it context-keeper sh" -ForegroundColor Gray
    Write-Host "  停止监控: Ctrl+C" -ForegroundColor Gray
}

# 主逻辑
if ($Watch) {
    Write-Host "开始实时监控（每 $Interval 秒刷新一次）..." -ForegroundColor Green
    Write-Host "按 Ctrl+C 停止监控`n" -ForegroundColor Gray

    while ($true) {
        Get-DockerStatus
        Start-Sleep -Seconds $Interval
    }
} else {
    Get-DockerStatus
}
