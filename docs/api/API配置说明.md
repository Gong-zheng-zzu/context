# API 配置说明

前端页面统一通过 `web/js/config.js` 解析后端地址，业务页面不再需要逐页修改 `localhost`。

API 地址优先级如下：

1. URL 参数：`?api=https://api.example.com`
2. 部署注入：`window.__CONTEXT_KEEPER_API_BASE__ = "https://api.example.com"`
3. 页面 `<meta name="context-keeper-api" content="https://api.example.com">`
4. 自动识别：同源部署使用当前来源；本地静态端口 `3000/5173/5500/8000/8080/8090/8099/8889` 自动指向同一主机的 `8088`。

## Docker 部署

后端默认监听容器内 `8088`，宿主机端口由 `HOST_PORT` 控制：

```powershell
$env:HOST_PORT = "8088"
$env:ALLOWED_ORIGINS = "http://localhost:8088,http://127.0.0.1:8088"
docker compose up -d --build context-keeper
```

如果前端由独立静态服务器提供，例如 `8099`，需要把它加入白名单：

```powershell
$env:ALLOWED_ORIGINS = "http://localhost:8088,http://127.0.0.1:8088,http://localhost:8099,http://127.0.0.1:8099"
docker compose up -d --build context-keeper
```

也可以直接打开：

```text
http://localhost:8099/web/index.html?api=http://localhost:8088
```

## 反向代理部署

如果 Nginx 将 `/api` 和 `/health` 代理到 Context-Keeper，并且页面与 Nginx 同源，不需要配置 `?api`。生产环境只设置真实前端来源：

```text
ALLOWED_ORIGINS=https://memory.example.com
```

不要把 JWT、模型密钥或数据库密码写入前端配置。前端配置只允许出现 API origin；认证令牌仍由页面会话保存并通过 `Authorization` 请求头发送。
