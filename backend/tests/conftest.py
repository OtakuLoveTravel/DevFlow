"""在收集测试文件前注册临时数据库所需的公共模型。"""
import pytest

from task_center.core.database import Base
import task_center.integrations.records  # noqa: F401
import task_center.entrypoints.mcp.models  # noqa: F401

import task_center.records03  # noqa: F401
import task_center.execution_records  # noqa: F401
import task_center.workbench_models  # noqa: F401
import task_center.devices  # noqa: F401

# 冻结初始表名，避免其他测试文件的导入掩盖公共注册遗漏。
_INITIAL_TABLES = frozenset(Base.metadata.tables)


@pytest.fixture(scope="session")
def initial_model_tables():
    return _INITIAL_TABLES
