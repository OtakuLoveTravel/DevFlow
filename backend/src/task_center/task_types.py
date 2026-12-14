"""可新建的任务类型与可导出的类型材料，不包含导入档案或授权字段。"""

TASK_TYPES = {
    'requirement': '需求', 'ticket': '工单', 'bug': '缺陷',
    'development': '开发任务', 'document': '文件任务',
}

MATERIAL_FIELDS = {
    'requirement': {'problem': '需要解决的问题', 'affected_users': '受影响的人', 'scope': '功能范围', 'examples': '验收例子'},
    'ticket': {'channel': '问题来源', 'symptom': '问题现象', 'impact': '影响范围', 'expected_reply': '期望回复'},
    'bug': {'environment': '复现环境', 'steps': '复现步骤', 'expected': '预期结果', 'actual': '实际结果', 'impact': '影响范围', 'verification': '验证方式'},
    'development': {'scope': '工作范围', 'dependencies': '依赖条件', 'output': '预期产出'},
    'document': {'template_version': '模板版本', 'format': '交付格式', 'sample': '样例说明'},
}


def material_text(task: dict) -> str:
    fields = task.get('fields') or {}
    lines = []
    for key, label in MATERIAL_FIELDS.get(task.get('type'), {}).items():
        value = fields.get(key, fields.get(label))
        if isinstance(value, str) and value.strip():
            lines.append(f'{label}：{value}')
    return '\n'.join(lines)
