# 忆安智护 - 快速测试启动脚本

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  忆安智护 Context-Keeper 快速启动" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""

# 设置环境变量禁用CGO
$env:CGO_ENABLED = "0"
$env:GIN_MODE = "release"
$env:HTTP_SERVER_PORT = "8088"

Write-Host "✓ 环境变量已设置: CGO_ENABLED=0" -ForegroundColor Green
Write-Host ""

# 切换到脚本所在目录
Set-Location $PSScriptRoot

Write-Host "正在启动服务器 (禁用CGO)..." -ForegroundColor Yellow
Write-Host "命令: go run -tags http .\cmd\server\main_http.go" -ForegroundColor Gray
Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  访问地址 (服务启动后):" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  技术监控台: http://localhost:8088/tech_dashboard.html" -ForegroundColor White
Write-Host "  多模态演示: http://localhost:8088/multimodal_demo.html" -ForegroundColor White
Write-Host "  因果推理:   http://localhost:8088/causal_reasoning_viz.html" -ForegroundColor White
Write-Host "  删除验证:   http://localhost:8088/deletion_proof.html" -ForegroundColor White
Write-Host ""
Write-Host "  健康检查:   http://localhost:8088/health" -ForegroundColor White
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "按 Ctrl+C 停止服务器" -ForegroundColor Yellow
Write-Host ""

# 启动服务器
go run -tags http .\cmd\server\main_http.go
