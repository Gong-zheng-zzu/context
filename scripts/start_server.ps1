# 忆安智护 - HTTP服务器启动脚本
# 用法（在仓库根目录执行）: .\scripts\start_server.ps1

Write-Host "=====================================" -ForegroundColor Cyan
Write-Host "  忆安智护 Context-Keeper 启动中..." -ForegroundColor Cyan
Write-Host "=====================================" -ForegroundColor Cyan
Write-Host ""

# 切换到项目根目录
Set-Location (Split-Path -Parent $PSScriptRoot)

# 检查Go环境
Write-Host "[1/4] 检查Go环境..." -ForegroundColor Yellow
$goVersion = go version
if ($LASTEXITCODE -eq 0) {
    Write-Host "✓ Go环境正常: $goVersion" -ForegroundColor Green
} else {
    Write-Host "✗ Go未安装或未配置到PATH" -ForegroundColor Red
    exit 1
}

# 检查依赖
Write-Host ""
Write-Host "[2/4] 检查Go模块依赖..." -ForegroundColor Yellow
if (Test-Path "go.mod") {
    Write-Host "✓ go.mod 存在" -ForegroundColor Green
    # 静默下载依赖(如果缺失)
    go mod download 2>&1 | Out-Null
} else {
    Write-Host "✗ go.mod 不存在" -ForegroundColor Red
    exit 1
}

# 编译服务器
Write-Host ""
Write-Host "[3/4] 编译HTTP服务器..." -ForegroundColor Yellow
$buildOutput = go build -tags http -o bin\context-keeper.exe .\cmd\server\main_http.go 2>&1

if ($LASTEXITCODE -eq 0) {
    Write-Host "✓ 编译成功: bin\context-keeper.exe" -ForegroundColor Green
} else {
    Write-Host "✗ 编译失败:" -ForegroundColor Red
    Write-Host $buildOutput -ForegroundColor Red
    exit 1
}

# 启动服务器
Write-Host ""
Write-Host "[4/4] 启动服务器..." -ForegroundColor Yellow
Write-Host ""
Write-Host "=====================================" -ForegroundColor Cyan
Write-Host "  服务器启动成功!" -ForegroundColor Green
Write-Host "=====================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "访问地址:" -ForegroundColor Yellow
Write-Host "  技术监控台: http://localhost:8088/tech_dashboard.html" -ForegroundColor Cyan
Write-Host "  多模态演示: http://localhost:8088/multimodal_demo.html" -ForegroundColor Cyan
Write-Host "  因果推理:   http://localhost:8088/causal_reasoning_viz.html" -ForegroundColor Cyan
Write-Host "  删除验证:   http://localhost:8088/deletion_proof.html" -ForegroundColor Cyan
Write-Host ""
Write-Host "健康检查:     http://localhost:8088/health" -ForegroundColor Cyan
Write-Host "API文档:      http://localhost:8088/competition_console.html" -ForegroundColor Cyan
Write-Host ""
Write-Host "按 Ctrl+C 停止服务器" -ForegroundColor Yellow
Write-Host ""

# 运行服务器
.\bin\context-keeper.exe
