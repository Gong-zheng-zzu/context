@echo off
REM 忆安智护 - HTTP服务器启动脚本 (Windows批处理版本)
echo =====================================
echo   忆安智护 Context-Keeper 启动中...
echo =====================================
echo.

cd /d %~dp0

REM 设置环境变量
set CGO_ENABLED=0
set GIN_MODE=release
set HTTP_SERVER_PORT=8088

echo [1/3] 检查Go环境...
go version >nul 2>&1
if %errorlevel% neq 0 (
    echo ✗ Go未安装或未配置到PATH
    pause
    exit /b 1
)
echo ✓ Go环境正常

echo.
echo [2/3] 编译HTTP服务器 (禁用CGO)...
go build -tags http -o bin\context-keeper.exe .\cmd\server\main_http.go
if %errorlevel% neq 0 (
    echo ✗ 编译失败
    pause
    exit /b 1
)
echo ✓ 编译成功: bin\context-keeper.exe

echo.
echo [3/3] 启动服务器...
echo.
echo =====================================
echo   服务器启动成功!
echo =====================================
echo.
echo 访问地址:
echo   技术监控台: http://localhost:8088/tech_dashboard.html
echo   多模态演示: http://localhost:8088/multimodal_demo.html
echo   因果推理:   http://localhost:8088/causal_reasoning_viz.html
echo   删除验证:   http://localhost:8088/deletion_proof.html
echo.
echo 健康检查:     http://localhost:8088/health
echo.
echo 按 Ctrl+C 停止服务器
echo.

bin\context-keeper.exe
