# 插件签名、更新与回退

2026-12-16 · 已实现。使用独立密钥和临时用户目录完成自动化验证。Claude 原生扩展安装、Cursor 与 CodeBuddy 真实宿主及 Windows 环境仍需现场验收。

## 发布方管理

首次生成 v2 分发清单或安装包时，服务使用已有的 `cryptography` 在本机生成 Ed25519 私钥。默认位置为数据目录下的 `.signing/plugins.ed25519`。可通过 `TASK_CENTER_PLUGIN_SIGNING_KEY_FILE` 指定独立绝对路径，建议使用持久化密钥目录。运行账户需要对已有密钥有读取权限，首次生成时需要对父目录有写入权限。私钥为 32 字节原始数据，Unix 权限设为 `0600`，Windows 仅授权服务账户读取。

- 私钥独立于 Agent Key、登录密码和邮件密钥。限制访问，不放在可下载目录、仓库、日志、聊天或普通应用备份中。首次生成后单独加密备份，并在迁移主机时先恢复密钥。缺失时生成新密钥，旧安装将拒绝自动更新。
- 发布前核查镜像和插件源码。插件文件或打包逻辑有变动时递增 [VERSION](../backend/src/task_center/agent_plugins.py)，不要复用已发布版本。每个部署来源都写入包内，因此域名变更也需重新核对来源。
- 签名覆盖单包文件摘要、版本、来源和客户端。分离签名覆盖发布元数据，包括下载地址、安装器摘要和整包摘要。v2 清单整体另签一次。每个签名的 `payload` 为 Base64 编码的已签名字节。先验签再解析，不能仅验证签名而继续相信未经核对的平行字段。
- 公钥指纹为 DER 格式 SubjectPublicKeyInfo 的 SHA-256 小写十六进制值。管理员通过独立可信渠道告知用户。仅从同一个未受信 HTTP 地址同时下载程序、公钥和指纹无法证明发布者身份。生产建议使用受信 HTTPS。

管理员可在部署主机的仓库根目录、使用服务的 Python 环境与相同数据目录配置，核对实际私钥对应的公钥指纹。以下命令只读取已有文件，不输出私钥。

```bash
PYTHONPATH=backend/src .venv/bin/python - <<'PY'
import os, hashlib
from pathlib import Path
from task_center.core.database import DATA_DIR
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
p = Path(os.environ.get('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE', DATA_DIR/'.signing/plugins.ed25519'))
key = Ed25519PrivateKey.from_private_bytes(p.read_bytes())
print(hashlib.sha256(key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).hexdigest())
PY
```

## 安装与更新

使用 Node.js 18 以上版本。先核对平台、指纹与预期版本。建议在可信终端设置环境变量 `DEVFLOW_SIGNING_FINGERPRINT` 为管理员确认的 64 位指纹后运行平台提供的单命令。该命令先核对安装器摘要，再校验内嵌文件签名。已安装客户端使用本机记录的原签名指纹。不要在未核实来源时直接运行下载的脚本。

手工安装时可先使用独立取得的[验签脚本](../plugins/verify.cjs)验证完整安装包。以 Claude Desktop 为例，在可信仓库根目录运行。将域名、版本和指纹替换为管理员核对过的值，签名与文件须为同次发布。

```bash
base='https://tasks.example.org'
version='2.0.2'
fingerprint='替换为管理员提供的公钥指纹'
dir='.agent-tmp/verify-plugin'
mkdir -p "$dir"
curl -fsS "$base/agent-subscription/plugins/claude.mcpb" -o "$dir/claude.mcpb"
curl -fsS "$base/agent-subscription/plugins/claude/signature.json" -o "$dir/signature.json"
node plugins/verify.cjs "$dir/claude.mcpb" "$dir/signature.json" "$fingerprint" "$base" "$version"
```

确认输出的文件名和版本后再导入 Claude Desktop。其他包使用相应文件名和客户端标识。验签失败应停止，核对来源、发布时间、版本及密钥。Claude 使用宿主安装管理，回退时重新验证并手动导入保留的上一版。该分离签名不代替宿主自身的签名或审批要求。

## 受管客户端回退

Codex、CodeBuddy CLI 与 CodeBuddy IDE 的标识分别为 `codex`、`codebuddy` 和 `codebuddy-ide`。再次运行同源安装命令即可更新。安装器拒绝换源、换签名密钥、同版本内容变化及自动降级。原始目录或配置有未托管修改时会停止。已成功更新时保留一份上一版。安装记录位于 `~/.devflow/marketplaces/<client>/.devflow-managed.json` 的 `history`，最多保留 50 次成功操作。注册失败时恢复之前的受管目录并尝试将宿主指向旧版。首次安装没有旧版本时，需处理宿主错误后重试。注册后的身份授权失败单独重试，无需重复授权已有设备。

确认回退后在客户端执行以下命令。以 Codex 为例，不需要下载旧安装脚本。重启宿主，核对加载版本和设备连接。若宿主拒绝旧版，先检查宿主插件缓存和市场注册，不要直接覆盖本机配置。

```bash
node "$HOME/.devflow/marketplaces/codex/install.cjs" --rollback
```

实现依据为 [cryptography Ed25519](https://cryptography.io/en/44.0.0/hazmat/primitives/asymmetric/ed25519/) 和 [Node.js crypto](https://nodejs.org/api/crypto.html)，核对日期为 2026-12-16。可在已安装后端开发依赖和 Node 的仓库根目录执行本地验证。

```bash
.venv/bin/python -m pytest -q backend/tests/test_agent_plugins.py backend/tests/test_plugin_install.py backend/tests/test_agent_subscription.py
```
