# 启动 Context-Keeper 服务器（本地二进制 + 演示登录凭据）
#
# 说明：
# - DEMO_AUTH_PASSWORD 是旧版（/api/auth/login）的共享密码；
# - DEMO_AUTH_CREDENTIALS 用于限定 /api/auth/login 允许的用户；
# - DEMO_AUTH_ROLE_CREDENTIALS 用于 /api/role/login（门户、审计页的按角色登录），
#   缺少该变量时角色页只能返回“角色与用户不匹配”。

$env:DEMO_AUTH_PASSWORD = 'demo_pass_2024'
$env:JWT_SECRET = 'competition_jwt_secret_key_2024_secure_random_string'

# 演示账户：user_id:password
$env:DEMO_AUTH_CREDENTIALS = @(
    'eval_user_001:demo_pass_2024',
    'caregiver_001:demo_pass_2024',
    'caregiver_wang:demo_pass_2024',
    'caregiver_li:demo_pass_2024',
    'caregiver_zhang:demo_pass_2024',
    'caregiver_liu:demo_pass_2024',
    'doctor_001:demo_pass_2024',
    'doctor_wang:demo_pass_2024',
    'family_001:demo_pass_2024',
    'elder_001:demo_pass_2024',
    'evaluator_001:eval_pass_2024',
    'admin_user:admin_pass_2024',
    'security_auditor_001:audit_pass_2024'
) -join ','

# 角色凭据：user_id:password:role（门户/审计页/管理接口使用）
$env:DEMO_AUTH_ROLE_CREDENTIALS = @(
    'caregiver_001:demo_pass_2024:caregiver',
    'caregiver_wang:demo_pass_2024:caregiver',
    'caregiver_li:demo_pass_2024:caregiver',
    'caregiver_zhang:demo_pass_2024:caregiver',
    'caregiver_liu:demo_pass_2024:caregiver',
    'doctor_001:demo_pass_2024:doctor',
    'doctor_wang:demo_pass_2024:doctor',
    'family_001:demo_pass_2024:family',
    'elder_001:demo_pass_2024:elder',
    'evaluator_001:eval_pass_2024:evaluator',
    'admin_user:admin_pass_2024:admin',
    'security_auditor_001:audit_pass_2024:security_auditor'
) -join ','

Write-Host "✓ 环境变量已设置："
Write-Host "  DEMO_AUTH_PASSWORD           = $env:DEMO_AUTH_PASSWORD"
Write-Host "  DEMO_AUTH_CREDENTIALS        = $($env:DEMO_AUTH_CREDENTIALS.Split(',').Count) 个账户"
Write-Host "  DEMO_AUTH_ROLE_CREDENTIALS   = $($env:DEMO_AUTH_ROLE_CREDENTIALS.Split(',').Count) 个角色账户"
Write-Host "  JWT_SECRET                   = 已设置"
Write-Host ""

Set-Location $PSScriptRoot

# 停止现有进程
Get-Process -Name context-keeper -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 500

# 启动服务器
Write-Host "正在启动服务器..."
.\bin\context-keeper.exe
