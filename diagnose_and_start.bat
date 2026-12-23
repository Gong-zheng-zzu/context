@echo off
echo =========================================
echo   忆安智护 - CGO诊断与快速启动
echo =========================================
echo.

cd /d %~dp0

echo [诊断 1/4] 检查Go环境...
go version
if %errorlevel% neq 0 (
    echo ✗ Go未安装
    pause
    exit /b 1
)
echo.

echo [诊断 2/4] 检查GCC/MinGW (CGO需要)...
gcc --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ⚠ GCC未找到 - 将禁用CGO
    set CGO_ENABLED=0
) else (
    echo ✓ GCC已安装
    gcc --version
    set CGO_ENABLED=1
)
echo.

echo [诊断 3/4] 查看Go环境变量...
go env CGO_ENABLED
go env GOARCH
go env GOOS
echo.

echo [诊断 4/4] 尝试启动服务器...
echo 环境设置: CGO_ENABLED=%CGO_ENABLED%
echo.

REM 设置环境变量
set GIN_MODE=release
set HTTP_SERVER_PORT=8088

echo =========================================
echo   启动命令: go run -tags http .\cmd\server\main_http.go
echo =========================================
echo.
echo 访问地址:
echo   技术监控台: http://localhost:8088/tech_dashboard.html
echo   健康检查:   http://localhost:8088/health
echo.
echo 按 Ctrl+C 停止服务器
echo.

go run -tags http .\cmd\server\main_http.go
pause
