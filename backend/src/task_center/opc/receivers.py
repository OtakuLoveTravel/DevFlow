"""只展示允许的接收方与模型。路径、凭证名和凭证值均不随规划请求下发。"""
import os
import re
from urllib.parse import urlparse

from task_center.core.errors import AppError
from task_center.integrations import providers
from task_center.opc.goals import digest


PERSONAL_MODEL = "opc_local"


def _personal_config():
    """部署管理员可单独为个人工作台指定本机服务，绝不改写或回退到团队配置。"""
    port = os.getenv("TASK_CENTER_OPC_LOCAL_PORT", "")
    model = os.getenv("TASK_CENTER_OPC_LOCAL_MODEL", "")
    key = os.getenv("TASK_CENTER_OPC_LOCAL_API_KEY", "")
    if (not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535
            or not re.fullmatch(r"[\w][\w./:+-]{0,119}", model)
            or not re.fullmatch(r"[!-~]{1,4096}", key)):
        return {}
    provider = dict(name=PERSONAL_MODEL, base_url=f"http://127.0.0.1:{port}/v1",
                    api_mode="chat_completions", models=[model], api_key_env="TASK_CENTER_OPC_LOCAL_API_KEY")
    return dict(providers=[provider], allowed_hosts=["127.0.0.1"], timeout_seconds=60)


def options(db, config=None):
    if config is None:
        return options(db, providers.model_config(db)) + options(db, _personal_config())
    result = []
    for p in config.get("providers", []):
        try:
            url = p["base_url"].rstrip("/")
            dest = urlparse(url)
            if (dest.username or dest.password or dest.query or dest.fragment or not dest.hostname
                    or dest.hostname not in config.get("allowed_hosts", []) or dest.scheme not in ("https","http")
                    or (dest.scheme == "http" and dest.hostname in providers.DEFAULT_HOSTS)):
                continue
            for model in p.get("models", []):
                if not model or not isinstance(model,str):
                    continue
                target = digest([p["name"], url, model, p.get("api_mode","responses")])
                result.append(dict(id=target, host=dest.netloc, scheme=dest.scheme, provider=p["name"], model=model))
        except (ValueError, KeyError, TypeError):
            continue
    return result


def chosen(db, ident, config=None):
    matches = [p for p in options(db, config) if p["id"] == ident]
    if len(matches) != 1:
        raise AppError("MODEL_NOT_CONFIGURED", "接收方已不可用，请使用模板", 409)
    return matches[0]


def resolve(db, approved):
    config = _personal_config() if approved.get('provider') == PERSONAL_MODEL else providers.model_config(db)
    receiver = chosen(db, approved["id"], config)
    p, model = providers.resolve_provider(config, receiver["provider"], receiver["model"])
    # 兼容配置可能包含同名供应商。必须绑定实际命中的整条接收路径。
    if approved != receiver or receiver not in options(db, dict(config, providers=[p])):
        raise AppError("MODEL_NOT_CONFIGURED", "接收方已变化，请使用模板", 409)
    return config, p, model
