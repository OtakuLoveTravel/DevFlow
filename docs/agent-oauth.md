# 使用 HTTPS 授权远程 MCP 插件

2026-12-16 · 后端与隔离测试已实现，未在目标宿主完成 OAuth 联调。面向能预先登记客户端 ID、支持授权码和 PKCE 的公共客户端。仅当用户需要远程 MCP 且组织允许向该客户端提供相应数据时启用。原有[本机插件](agent-plugins.md)与[独立 Bearer 凭证](mcp-contract.md)不依赖此功能。

## 启用范围

- 在同一个 HTTPS 源上提供登录页、授权页和 `/mcp`。要求客户端和用户浏览器都能访问该源并信任证书。仅允许内网时使用内网 DNS 和组织证书。云端连接器如果访问不到内网，请继续使用本机插件，不要为了接通测试直接开放公网。
- 默认关闭。仅设置 `TASK_CENTER_PUBLIC_URL` 为 HTTPS 且配置合法的非空 `TASK_CENTER_MCP_OAUTH_CLIENTS` 时提供发现和授权。客户端 ID 由管理员与客户端预先约定，回调须为已核实归属的完整 HTTPS 地址。禁止通配、用户名密码、查询串、片段、HTTP 及自定义协议。未提供动态注册、客户端密钥认证、OIDC、密码模式或刷新令牌。只支持这些模式的客户端不能接入。
- 配对和 OAuth 是不同的授权路径。OAuth 默认仅有 `workbench:read`，可额外请求 `tasks:read` 和 `tasks:create`，每次展示实际权限并重新选择本人项目。不能请求派发、领取、写进度、管理、附件或验收权限。创建只产生草稿，发布和执行授权仍由本人操作。
- 授权码限 120 秒，一次性使用。访问令牌有效期 15 分钟，专用于本实例的 `/mcp`。令牌过期后重新登录授权。若重复兑换相同授权码且客户端与 PKCE 证明一致，已颁发的令牌同时撤销。浏览器退出会使尚未兑换的授权码失效，已签发令牌请单独撤销。

## 内网 HTTPS 入口示例

先阅读[升级与恢复](deploy-105.md)，备份并演练包含迁移 `0029` 的数据库副本。在独立试点实例配置环境，替换下列测试域名、端口、客户端 ID 和回调。不要改动仍在使用 HTTP 的生产实例。部署时若 Compose 的 `environment` 已固定公开地址，需要同步修改该层。

```dotenv
TASK_CENTER_PUBLIC_URL=https://tasks.example.test
TASK_CENTER_MCP_OAUTH_CLIENTS={"approved-client":["https://client.example.test/devflow/callback"]}
```

以下片段放在 Nginx 的 `http` 配置内。只监听获准内网接口，将应用端口仅绑定到同机回环地址。若由容器代理，将上游换成隔离网络服务名。仅信任实际代理来源传递的协议头。确认 Uvicorn 的受信任代理设置与容器内看到的来源地址一致。后端根据 HTTPS 协议和 Host 校验受众，代理设置错误会使发现端点返回 404。示例未包含组织自己的网段访问控制和文件大小策略，上线前按现有策略补齐。

```nginx
limit_req_zone $binary_remote_addr zone=oauth_clients:10m rate=5r/s;
server {
    listen 192.168.1.105:443 ssl;
    server_name tasks.example.test;
    ssl_certificate /etc/nginx/tls/tasks.crt;
    ssl_certificate_key /etc/nginx/tls/tasks.key;
    access_log off;
    proxy_set_header Host tasks.example.test;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header Authorization $http_authorization;
    location /oauth/ {
        limit_req zone=oauth_clients burst=15 nodelay;
        client_max_body_size 64k;
        proxy_hide_header Referrer-Policy;
        add_header Referrer-Policy no-referrer always;
        proxy_pass http://127.0.0.1:18016;
    }
    location / {
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_read_timeout 120s;
        proxy_pass http://127.0.0.1:18016;
    }
}
```

不要记录授权请求查询串、回调查询串、请求正文、Cookie、Authorization 头或令牌响应。上游、客户端回调服务、网关和链路追踪均应关闭敏感内容采集。示例中的明文代理段仅适用于本机受控连接。

## 客户端流程

1. 请求 `/.well-known/oauth-protected-resource/mcp` 或读取 `/mcp` 返回的 401 挑战中的 `resource_metadata`。核对资源 URL 和授权服务器。在 `/.well-known/oauth-authorization-server` 读取授权、令牌与撤销地址。
2. 客户端安全生成独立的随机 `state` 和 PKCE `code_verifier`，长度 43 至 128 个 URL 安全字符。将验证串的 SHA-256 字节摘要编码为无填充 Base64URL，作为 `code_challenge`。浏览器 GET `/oauth/authorize`，携带 `response_type=code`、`client_id`、`redirect_uri`、`state`、`resource=https://tasks.example.test/mcp`、`code_challenge_method=S256`、`code_challenge`，按需携带空格分隔的 `scope`。须标准 URL 编码。
3. 未登录时在新标签页打开平台登录，回到授权页刷新。核对账号、客户端 ID、回调地址和权限，手动选择项目并同意或拒绝。页面使用本人 Cookie 和 CSRF 令牌提交。拒绝时回调带 `error=access_denied`。非法请求、未登记的回调或授权失效时就地报错。
4. 客户端验证回调 `state`。以表单编码 POST `/oauth/token`，携带 `grant_type=authorization_code`、`client_id`、`redirect_uri`、`resource`、`code` 和 `code_verifier`。服务端复核会话、项目授权、资源、回调和 PKCE。返回的 `access_token` 仅在 `Authorization: Bearer` 头使用，不能作为本机插件的个人 Key，也不能用于下载、上传或读取个人目录。
5. 客户端断开时通过表单 POST `/oauth/revoke`，提交 `client_id` 和 `token`。用户也可在「在线 MCP」吊销对应的 OAuth 凭证。不能将它轮换为永久凭证或额外增加权限。若临时关闭授权，清空客户端配置并重启。重新启用前对未到期且不再需要的令牌逐个吊销。

## 验证与回退

仓库根目录已有后端测试依赖时运行以下命令。隔离测试覆盖显式 HTTPS 开关、登录与 CSRF、项目权限、拒绝、客户端及回调匹配、PKCE、受众、重放、撤销与过期。

```bash
.venv/bin/python -m pytest -q backend/tests/test_agent_oauth.py backend/tests/test_migrations.py
```

部署后在受信客户端使用 curl 核对公开元数据和未登录响应。替换为真实地址，保留证书校验，不传凭证。前两项应为 200，第三项应为 401 且返回正确的 `WWW-Authenticate`。

```bash
base=https://tasks.example.test
curl -fsS "$base/.well-known/oauth-protected-resource/mcp"
curl -fsS "$base/.well-known/oauth-authorization-server"
curl -si -X POST "$base/mcp"
```

回退前先停用授权入口，撤销所有未过期 OAuth 凭证并备份。迁移 `0029` 降级会停用表内相关凭证并删除授权码记录。禁止让缺少 OAuth 受众校验的旧程序直接读取仍有有效 OAuth 凭证的新库。按升级手册恢复匹配版本，并复核既有独立 Bearer 接入。

## 协议依据

2026-12-16 核对 [MCP 授权规范](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)、[资源元数据 RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)、[授权服务器元数据 RFC 8414](https://www.rfc-editor.org/rfc/rfc8414)、[资源指示 RFC 8707](https://www.rfc-editor.org/rfc/rfc8707)、[PKCE RFC 7636](https://www.rfc-editor.org/rfc/rfc7636)、[授权码 RFC 6749](https://www.rfc-editor.org/rfc/rfc6749#section-4.1)、[撤销 RFC 7009](https://www.rfc-editor.org/rfc/rfc7009) 和 [OAuth 安全实践 RFC 9700](https://www.rfc-editor.org/rfc/rfc9700)。本实现仅覆盖上述预注册公共客户端场景，尚未做第三方协议认证。
