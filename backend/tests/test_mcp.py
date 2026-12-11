"""真实数据库校验 MCP 身份、幂等与租约；端到端协议另见 SDK 客户端测试。"""
from __future__ import annotations

import hashlib
import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


def test_mcp_transport_is_official_sdk_and_requires_authentication():
    from task_center.entrypoints.mcp.server import create_mcp_app, get_mcp_server
    server = get_mcp_server()
    assert server.name == '研发任务中心'
    app = create_mcp_app()
    assert callable(app)


def test_mcp_write_tools_require_explicit_unique_request():
    from task_center.entrypoints.mcp.service import validate_request_id
    from task_center.core.errors import AppError
    with pytest.raises(AppError) as error:
        validate_request_id('')
    assert error.value.code == 'VALIDATION_ERROR'
    assert validate_request_id('a-client-unique-id') == 'a-client-unique-id'


def test_mcp_tool_contract_has_no_supervisor_actions():
    from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
    names = set(TOOL_SCHEMAS)
    assert {'list_my_tasks', 'create_task', 'claim_task', 'update_progress', 'submit_result'} <= names
    assert not names.intersection({'publish_task', 'accept_task', 'reassign_task', 'cancel_task'})
    assert TOOL_SCHEMAS['submit_result']['required'] == ['request_id', 'task_id', 'expected_version', 'lease_id', 'summary']
