"""加载所有模块元数据，保证单文件及完整套件建立同一结构。"""
import task_center.integrations.records  # noqa: F401
import task_center.entrypoints.mcp.models  # noqa: F401

import task_center.records03  # noqa: F401
import task_center.execution_records  # noqa: F401
import task_center.workbench_models  # noqa: F401
