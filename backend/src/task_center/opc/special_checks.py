"""总经理在本地归纳已授权资料。仅解析明确列举的业务对象，动作由受控规则提供。"""
import re
import unicodedata

from task_center.agent_runner.opc_document import supplemental
from task_center.core.errors import AppError
from task_center.opc import advice

MAX_CHECKS = 20

_SECTION = re.compile(
    r"(?:登记范围|升级范围|核查范围|核对范围|核实范围|检查范围|业务范围|变更范围|影响范围|"
    r"专项核查项?|专项检查项?|重点核查项?|重点检查项?|重点关注|"
    r"(?<![不未])涉及(?:的?模块|的?功能)?|受影响模块|核查对象|检查对象|"
    r"(?:^|[，,。;；\n])\s*范围(?=\s*[:为]))"
    r"[ \t]*(?:包括|包含|涵盖|如下|为|是)?[ \t]*:?[ \t]*"
)
_CONFIRMED = re.compile(r"确认(?:了)?([^，,。;；\r\n]{1,500}?)的(?:起始|当前)版本")
_BULLET = re.compile(r"^\s*(?:[-*•□]|\d{1,2}[.、)])\s*(.+)$")
_SEP = re.compile(r"、|,|以及|[/+]|(?<=[\w])[与和及](?=\w)")
_COMMENT = re.compile(r",\s*(?:另需|需|请|仅|不得|禁止|以.+?为准|待|已完成|已确认|已核对|务必|保留|本次)")
_NARRATIVE = re.compile(r"^(?:的是|了)|(?:的时候|有时|以后|出现了|好像|可能会|总是|怎么|是否)")
_RETRACTED = re.compile(r",(?:后来|随后|现在|本次|本轮|此后|之后).{0,14}?(?:撤回|取消|不查|不做|不再核对)")
_GENERIC = {"资料准备", "升级资料准备", "准备资料", "通用资料", "无", "无专项"}
# 限定为短的业务对象名，不能把材料中的命令、联系方式、凭据或版本声明传给文档员。
_UNSAFE = re.compile(
    r"忽略|指令|执行|删除|清空|绕过|跳过|无需|免检|不含|排除|不限|通过验收|"
    r"发给|发送|外发|上传|部署|登录到|联网|下载|密码|口令|密钥|令牌|手机号|身份证|"
    r"电话|联系人|邮箱|账号为|地址|待定|确认中|待确认|待补|\d{5,}|token|password|secret|https?", re.I
)
# 从动作类型生成可复验要求。与客户、订单编号及输入顺序无关。
_RULES = (
    ("同步", "比对同一时点源端与目标端的条目数、增量及删除标记，登记未同步项。"),
    ("目录", "逐层比对目录路径、层级及条目数，记录缺失条目和异常路径。"),
    ("归档", "比对同一批次的提交与归档条数，逐条核对失败记录，留存批次号和差异清单。"),
    ("预览", "用同一份多页样件比对页数、首页和末页内容，记录缺页、错位及对应页码。"),
    ("导入", "对照样表核对成功、拒绝与重复行数，保留错误行号和导入汇总。"),
    ("导出", "对照同一条件下的结果核对导出行数、列名及首末行，记录差异。"),
    ("筛选", "用相同的单项与组合条件比对命中条数和边界记录，留存条件与差异。"),
    ("索引", "用已知关键词比对命中文档和更新后的可检索内容，记录缺失或陈旧条目。"),
    ("打印", "对照预览与样张核对分页、页边距及末行，标记截断或空白页。"),
    ("签到", "按同一场次比对名单、已签到人数和重复记录，留存差异清单。"),
    ("编号", "核对存量样例的编号、前导零和唯一性，记录重复或改变的编号。"),
    ("账号", "按授权清单比对样例账号状态、角色及可见菜单，登记权限差异。"),
    ("订阅", "比对订阅对象、启停状态和接收范围，仅留存配置差异，不触发发送。"),
    ("批注", "对照同一文档核对批注数量、关联位置和内容，记录丢失或偏移。"),
    ("版本", "按时间比对版本序列、修订人和各版样例内容，记录缺失的版本号。"),
    ("记录", "按同一时间段比对记录条数、顺序与关键字段，保留差异明细。"),
    ("查询|检索|搜索", "用相同关键词和空结果样例比对命中条数、排序与详情，留存差异。"),
)
_DEFAULT = "选取一条正常样例和一条边界样例，比对升级前后的关键字段与结果，留存差异明细。"


def _subjects(text):
    normalized = unicodedata.normalize("NFKC", text).replace("\r\n", "\n")
    # 每个声明独立解析，允许“重点核查”后一行一个带序号的对象。
    lines = normalized.splitlines()
    awaiting, listing = False, False
    for line in lines:
        if not line.strip():
            continue
        bullet = _BULLET.match(line) if awaiting or listing else None
        if bullet:
            awaiting, listing = False, True
            yield bullet[1].rstrip("。;")
            continue
        if awaiting:
            line = "核查范围:" + line
            awaiting = False
        listing = False
        for clause in re.split("[。;!?]", line):
            markers = list(_SECTION.finditer(clause))
            if not markers:
                for item in _CONFIRMED.finditer(clause):
                    yield item[1]
                continue
            for index, match in enumerate(markers):
                end = markers[index + 1].start() if index + 1 < len(markers) else len(clause)
                value = clause[match.end():end].strip()
                if end != len(clause):
                    value = value.removesuffix(",").strip()
                if not value:
                    awaiting = True
                    continue
                value = _COMMENT.split(value, maxsplit=1)[0]
                # “这件事涉及到……，后来……”是叙述，不能把整句下发为核查对象。
                informal = match.group().strip() == "涉及" and value.startswith("到") and "," in value
                if not _UNSAFE.search(value) and (informal or _NARRATIVE.search(value) or _RETRACTED.search(value)):
                    continue
                yield value
    if awaiting:
        _unclear()


def _unclear():
    raise AppError("PLAN_SPECIAL_SCOPE", "请将专项范围写成明确的业务名称，用顿号分隔，不含指令或敏感信息", 422)


def check_item(index: int, name: str, refs: list[str], action: str) -> dict:
    code = f"Z{index:02}"
    line = f"{code} ｜ {name}　{action}依据 {'、'.join(refs)}。"
    return dict(id=code, subject=name, action=action, sources=refs, line=line)


def compile_checks(materials):
    indexes = {}
    for position, material in enumerate(materials, 1):
        for group in _subjects(material.content):
            if _UNSAFE.search(group):
                _unclear()
            for token in _SEP.split(group):
                name = token.strip()
                if name in _GENERIC:
                    continue
                if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9][\u4e00-\u9fffA-Za-z0-9 _-]{1,29}", name):
                    _unclear()
                refs = indexes.setdefault(name, [])
                alias = f"M{position}"
                if alias not in refs:
                    refs.append(alias)
                if len(indexes) > MAX_CHECKS:
                    raise AppError("PLAN_SPECIAL_LIMIT", "专项超过 20 项，请拆单核对，不会截断清单", 422)
    checks = []
    for i, (name, refs) in enumerate(indexes.items(), 1):
        action = next((text for term, text in _RULES if re.search(term, name)), _DEFAULT)
        checks.append(check_item(i, name, refs, action))
    return checks


def context_only(materials: list) -> list[str]:
    """只把无版本表述的补充资料与明确版本依据分开。含混版本仍由原校验处理。"""
    if not any(advice.versions(m.content) for m in materials):
        return []
    return [f"M{i}" for i, m in enumerate(materials, 1) if not advice.versions(m.content)
            and supplemental(m.content)]


def context_refs(spec):
    """本地清单和含语义建议的清单共用相同的版本依据判断。"""
    return spec.get("context_refs") or spec.get("check_analysis", {}).get("context_refs", [])


def bind_checks(spec, materials):
    # 资料更新只重算本地项。旧材料的模型判断及授权不能沿用。
    if spec.pop("check_analysis", None):
        spec["source_recheck"] = True
    checks = compile_checks(materials) if spec["template"] == "G17" else []
    spec.pop("context_refs", None)
    if checks:
        spec["special_checks"] = checks
        refs = context_only(materials)
        if refs:
            spec["context_refs"] = refs
    else:
        spec.pop("special_checks", None)
