"""专项语义分析只连接经理已选定的本机推理服务。禁用环境代理、工具和重定向。"""
import json
import re
from time import monotonic

import httpx

from task_center.core.errors import AppError
from task_center.integrations import providers
from task_center.opc import advice, costs


def local_target(target: tuple) -> bool:
    _, provider, _ = target
    url = provider["base_url"].rstrip("/")
    if (provider.get("api_mode") != "chat_completions" or provider["name"] == "anthropic"
            or not re.fullmatch(r"https?://(?:127\.0\.0\.1|\[::1\])(?::[1-9][0-9]{0,4})?(?:/[a-zA-Z0-9_-]+)*", url)):
        return False
    try:
        return httpx.URL(url).host in ("127.0.0.1", "::1") and (httpx.URL(url).port or 0) <= 65535
    except httpx.InvalidURL:
        return False


def generate(target: tuple, messages: list[dict], limit: int) -> tuple[str, dict]:
    cfg, provider, model = target
    key = providers.get_secret(provider)
    if not key or not local_target(target):
        raise AppError("MODEL_UNAVAILABLE", "未指定可用的本机推理服务", 409)
    url = provider["base_url"].rstrip("/") + "/chat/completions"
    body = dict(model=model, messages=messages, temperature=0, max_tokens=limit, stream=False)
    seconds = max(1, min(costs.MODEL_SECONDS, int(cfg.get("timeout_seconds", costs.MODEL_SECONDS))))
    deadline = monotonic() + seconds
    data = bytearray()
    try:
        with httpx.Client(timeout=seconds, trust_env=False, follow_redirects=False) as client:
            with client.stream("POST", url, headers={"Authorization": "Bearer " + key,
                               "Accept-Encoding": "identity"}, json=body) as response:
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity") != "identity":
                    raise ValueError()
                for chunk in response.iter_bytes():
                    if monotonic() >= deadline or len(data) + len(chunk) > 131072:
                        raise ValueError()
                    data.extend(chunk)
        output = json.loads(data, object_pairs_hook=advice.unique)
        choice, = output["choices"]
        message = choice["message"]
        content = message["content"]
        if (choice["finish_reason"] != "stop" or message.get("tool_calls") or message.get("function_call")
                or not isinstance(content, str) or len(content) > 32000):
            raise ValueError()
        usage = output.get("usage") or {}
        counts = {k: v for k, v in usage.items() if k in ("prompt_tokens", "completion_tokens", "total_tokens")
                  and type(v) is int and 0 <= v < 2**53} if isinstance(usage, dict) else {}
        return content, counts
    except (httpx.HTTPError, ValueError, KeyError, TypeError, RecursionError, IndexError):
        raise AppError("MODEL_UNAVAILABLE", "本机模型未返回完整结果，保留本地规则", 502) from None
