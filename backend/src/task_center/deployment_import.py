"""本地部署文档导入。原件与源行仅加密存储，不连接其中的服务器。"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import re
import unicodedata
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.deployment_models import Deployment
from task_center.deployments import DeploymentService, encrypt, key
from task_center.import_workbook import require_admin
from task_center.models import Customer, Project, ProjectCustomer, ProjectMember, User, uid


SERVICE_HEADERS = {'系统名称', '业务系统名称', '服务名称', '应用名称', '系统', '项目名称'}
FIELD_HEADERS = {
    '数据库IP': 'database_address', '数据库地址': 'database_address',
    '数据库用户名': 'database_username', '数据库用户': 'database_username',
    '数据库密码': 'database_password', '数据库用户密码': 'database_password',
    '数据库服务名': 'database_schema', 'SID': 'database_schema', 'schema': 'database_schema',
    'oracle:数据库服务名postgres:数据库名/模式名': 'database_schema',
    '服务器IP': 'server_ip', '部署服务器ip': 'server_ip', '服务器ip': 'server_ip',
    '服务器账号': 'server_username', '管理账号': 'server_username',
    '服务器密码': 'server_password', '管理密码': 'server_password',
    '部署位置': 'deploy_directory', '部署路径': 'deploy_directory', '程序部署目录': 'deploy_directory',
    '安装路径': 'deploy_directory', '启动说明':'startup_instructions', '启动命令':'startup_instructions', '备注':'notes', '备份说明': 'backup_instructions', '重启说明': 'restart_instructions',
    '更新说明': 'update_instructions', '打包说明': 'build_instructions',
}
# Only explicit product synonyms; geography/customer names never select a product.
ALIASES = {
    '临床数据中心': ['CDR', 'CDR系统', '临床数据中心'],
    'CDR系统': ['CDR', 'CDR系统', '临床数据中心'],
    'CDR': ['CDR', 'CDR系统', '临床数据中心'],
    '患者主索引': ['患者主索引', '主索引管理'], '主索引管理': ['患者主索引', '主索引管理'],
    '单点登录': ['单点登录', '单点登录系统', 'SSO'], '单点登录系统': ['单点登录', '单点登录系统', 'SSO'],
    '主数据': ['主数据', '主数据管理'], '主数据管理': ['主数据', '主数据管理'],
    '患者360': ['患者360', '患者360视图', '患者信息360可视化系统'],
    '患者360视图': ['患者360', '患者360视图', '患者信息360可视化系统'],
}
SYNONYM_GROUPS = [
    ['CDR','CDR系统','临床数据中心','CDR临床数据中心'],
    ['患者主索引','主索引管理','患者主索引系统'],
    ['患者360','患者360视图','360患者视图','患者视图','患者信息360可视化系统','患者360视图系统'],
    ['主数据','主数据管理','主数据管理系统','主数据管理V2.0'],
    ['医护技主索引','医护技主索引系统'],
    ['单点登录','单点登录系统','SSO'],
    ['数据中心PC','数据中心PC端','数据中心','医生数据中心'],
    ['公立医院绩效考核','公立医院绩效考核系统','公立医院绩效系统','绩效系统'],
    ['数据中心企业号','数据中心企业微信号'],
    ['以评促建管理','以评促建','以评促建系统','以评促建管理系统','以评促建协同管理系统'],
    ['公立医院等级评审系统','三级医院等级评审系统','三级综合评审系统','等级医院评审系统'],
    ['统一通讯录管理系统','统一通讯录平台'],
    ['大数据日志监控','大数据日志监控平台'],
    ['帆软','帆软报表'],
    ['MDT后台','MDT系统'],
    ['业务闭环流程管理系统','业务闭环管理系统'],
    ['应急管理系统服务器','应急管理系统'],
    ['单病种上报管理','单病种系统','单病种管理系统'],
    ['数据质量监控','数据质量监控平台','数据质量监控系统'],
    ['标准数据集','数据标准集','电子标准数据集'],
    ['钉钉集成数据中心报表','钉钉报表'],
    ['AI运营分析报告','AI运营分析报告系统'],
    ['共享文档配置与管理CDA','结构化共享文档管理','共享文档','CDA文档生成系统'],
    ['《不良反应》和《药物滥用》','药物不良反应、滥用检测系统'],
]
for group in SYNONYM_GROUPS:
    for alias in group:
        ALIASES[alias] = group

INFRA = {'redis', 'es服务', 'maven仓库', '服务器资源', '文档安全档案'}


def text(value) -> str:
    return '' if value is None else str(value).strip()


def normalized(value) -> str:
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC',text(value))).casefold()


def _sheets(path: Path) -> list[dict]:
    if path.suffix.lower() == '.xlsx':
        workbook = load_workbook(path, data_only=False)
        result = []
        for sheet in workbook:
            rows = [[text(v) for v in row] for row in sheet.values]
            effective = [row[:] for row in rows]
            for merged in sheet.merged_cells.ranges:
                value = rows[merged.min_row - 1][merged.min_col - 1]
                for r in range(merged.min_row - 1, merged.max_row):
                    for c in range(merged.min_col - 1, merged.max_col):
                        effective[r][c] = value
            result.append({'name': sheet.title, 'rows': rows, 'effective': effective})
        workbook.close()
        return result
    if path.suffix.lower() == '.xls':
        import xlrd
        workbook = xlrd.open_workbook(path, formatting_info=True)
        result = []
        for sheet in workbook.sheets():
            rows = [[text(v) for v in sheet.row_values(i)] for i in range(sheet.nrows)]
            effective = [row[:] for row in rows]
            for r1, r2, c1, c2 in sheet.merged_cells:
                for r in range(r1, r2):
                    for c in range(c1, c2):
                        effective[r][c] = rows[r1][c1]
            result.append({'name': sheet.name, 'rows': rows, 'effective': effective})
        return result
    raise AppError('IMPORT_SOURCE_INVALID', '仅支持本地xlsx、xls或txt部署文档')


def _layout(sheet: dict):
    rows = sheet['rows']
    for i, row in enumerate(rows[:8]):
        # The server inventory's project/service is its application column, not its server name.
        if '服务器名称' in row and '应用名称' in row:
            return i, row.index('应用名称'), {j: FIELD_HEADERS.get(v, 'server_ip' if v == 'IP地址' else '') for j,v in enumerate(row)}, True
        service = next((j for j,v in enumerate(row) if v in SERVICE_HEADERS), None)
        if service is None:
            continue
        header_i = i + 1 if i + 1 < len(rows) and rows[i+1].count('IP') >= 1 else i
        header = rows[header_i]
        fields = {j: FIELD_HEADERS[v.replace('\n', '')] for j,v in enumerate(header) if v.replace('\n', '') in FIELD_HEADERS}
        # Grouped database/server/application headers: two IP/account/password groups.
        ips = [j for j,v in enumerate(header) if v == 'IP']
        if len(ips) >= 2 or (len(ips) == 1 and '部署位置' in header):
            db_col = ips[0]
            server_col = ips[1] if len(ips) >= 2 else db_col + 5
            for col, field in [(db_col,'database_address'),(db_col+2,'database_schema'),(db_col+3,'database_username'),(db_col+4,'database_password'),(server_col,'server_ip'),(server_col+1,'server_username'),(server_col+2,'server_password')]:
                fields[col] = field
        if '业务系统名称' in row and '地址' in row:
            fields[row.index('地址')] = 'database_address'
        return header_i, service, fields, False
    return None


def _safe_fields(values: dict) -> dict:
    result = {k: text(v) for k,v in values.items() if text(v)}
    if result.get('server_ip'):
        matches = re.findall(r'(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)', result['server_ip'])
        result['server_ip'] = next((ip for ip in matches if _valid_ip(ip)), '')
    if result.get('database_address'):
        # Embedded URL credentials remain only inside the encrypted original.
        result['database_address'] = re.sub(r'(?<=//)[^/@\s]+:[^/@\s]+@', '', result['database_address'])
    # Account/password bundles are retained exactly in encrypted source; split only explicit format.
    password = result.get('server_password', '')
    match = re.fullmatch(r'(root|administrator|admin)\s*[:：/\s]\s*(\S+)', password, re.I)
    if match and not result.get('server_username'):
        result['server_username'], result['server_password'] = match.groups()
    return result


def _valid_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


INSTRUCTION_FIELDS={'deploy_directory','startup_instructions','restart_instructions','backup_instructions','update_instructions','build_instructions','notes'}


def _directory(value):
    """仅识别明确绝对目录，URL、凭据、脚本/配置文件均不是部署目录。"""
    value=text(value).strip('"\'`')
    if not value or '://' in value or '@' in value or re.search(r'[\n\r\s;|&<>]',value):return ''
    if not (value.startswith('/') or re.match(r'^[A-Za-z]:[\\/]',value)):return ''
    if value.startswith('//') or re.search(r'\.(sh|bash|bat|cmd|exe|jar|war|ear|zip|tar|gz|yml|yaml|xml|conf|properties|json|sql|txt|log)$',value,re.I):return ''
    return value


def _instruction_fields(value):
    """仅解析明确备注内容，不扫描账号密码列，不执行其中的命令。"""
    result={};directories=[];startup=[]
    command=r'(?:bash\s|sh\s|nohup\s|java\s|docker\s+(?:run|start|compose\s+up|restart)\b|docker-compose\s+up\b|systemctl\s+(?:start|restart)\b|service\s+\S+\s+(?:start|restart)\b|pm2\s+start\b|(?:\./|/)[^\n]*?(?:start|startup)[^\n]*?\.sh\b|start\s+|cmd\s+/c\s|powershell\s)'
    for raw in str(value or '').splitlines():
        line=raw.strip()
        if not line or line.startswith(('#','//')):continue
        labelled=re.match(r'^(?:部署(?:路径|目录|位置)|程序部署目录|安装(?:路径|目录)|配置文件目录|目录)[：:]\s*(.+)$',line)
        if labelled:
            for candidate in re.split(r'[，,；;]',labelled.group(1)):
                directory=_directory(candidate)
                if directory:directories.append(directory)
        elif _directory(line):directories.append(_directory(line))
        explicit=re.match(r'^启动(?:命令|说明|方式)?[：:]\s*(.+)$',line)
        candidate=explicit.group(1).strip() if explicit else line
        human_instruction='启动' in line and not re.search(r'(?:未|没有|无法|不能)启动|启动失败',line)
        if human_instruction or re.match(command,candidate,re.I) or (candidate.startswith('cd ') and re.search(command,candidate,re.I)):
            startup.append(candidate)
            cd=re.search(r'(?:^|[;&])\s*cd\s+("[^"]+"|\S+)',candidate)
            if cd:
                directory=_directory(cd.group(1))
                if directory:directories.append(directory)
    if directories:result['deploy_directory']='\n'.join(dict.fromkeys(directories))
    if startup:result['startup_instructions']='\n'.join(dict.fromkeys(startup))
    return result


def _same_service(left,right):
    if normalized(left)==normalized(right):return True
    return normalized(right) in {normalized(v) for v in ALIASES.get(left,[])}


def _append_instruction(existing,value):
    if not value:return existing or ''
    if not existing:return value
    return existing if value in existing.splitlines() else existing+'\n'+value


def _text_fields(lines,conceal_credentials=True):
    fields = {}
    ip_pattern = r'(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)'
    for line in lines:
        if '服务器' in line:
            addresses = re.findall(ip_pattern,line)
            if addresses:fields['server_ip'] = addresses[0]
        credential = re.search(r'服务器账号密码[：:]\s*(.+)',line)
        if credential:
            value = credential.group(1).strip()
            pair = re.fullmatch(r'([^\s:：/]+)[：:/\s]+(\S+)',value)
            if pair:fields['server_username'],fields['server_password'] = pair.groups()
            else:fields['server_password'] = value
        database = re.search(r'数据库\S*\s+(' + ip_pattern + r')\s+(\S+)\s+(\S+)\s*$',line)
        if database:
            fields['database_address'],fields['database_username'],fields['database_password'] = database.groups()
        directory = re.match(r'配置文件目录[：:]\s*(.+)',line)
        if directory:fields['deploy_directory'] = directory.group(1)
        for prefix,field in [('重启','restart_instructions'),('备份','backup_instructions'),('更新','update_instructions'),('打包','build_instructions')]:
            if line.startswith(prefix) and re.search('[：:]',line):
                instruction = re.split('[：:]',line,maxsplit=1)[1].strip()
                fields[field] = instruction
    fields.update({k:v for k,v in _instruction_fields('\n'.join(lines)).items() if not fields.get(k)})
    secrets = [fields.get('server_password'),fields.get('database_password')]
    for field in ('startup_instructions','restart_instructions','backup_instructions','update_instructions','build_instructions'):
        if conceal_credentials and field in fields:
            for secret in secrets:
                if secret:fields[field] = fields[field].replace(secret,'[凭据见加密源文档]')
    return _safe_fields(fields)


def _status(record, deployed_document=False):
    source = record['source']
    remark = ''
    for i,header in enumerate(source.get('headers', [])):
        if header in ('备注','状态','部署状态') and i<len(source.get('row',[])):
            remark += source['row'][i]
    if any(word in remark for word in ('停止使用','已停用','已禁用')):
        return 'disabled', '来源明确停用记录'
    if any(word in remark for word in ('未部署','待部署','计划部署','规划')):
        return 'not_deployed', '来源明确待部署或规划记录'
    fields = record['fields']
    actual = bool(fields.get('server_ip') or fields.get('deploy_directory'))
    ports = any(header=='端口' and i<len(source.get('row',[])) and source['row'][i] for i,header in enumerate(source.get('headers',[])))
    endpoint = any(header in ('项目访问地址','应用地址','访问地址') and i<len(source.get('row',[])) and source['row'][i].startswith(('http://','https://')) for i,header in enumerate(source.get('headers',[])))
    if record['service'] not in ('服务器资源','文档安全档案') and (deployed_document or actual or ports or endpoint):
        return 'deployed', '原部署清单记录，未进行在线探测'
    return 'not_deployed', '来源未明确服务部署状态'


def parse_document(path: Path) -> dict:
    """返回内存中的敏感解析结果；调用方不得打印或写入非加密文件。"""
    path = Path(path)
    raw = path.read_bytes()
    if not raw or len(raw) > 30 * 1024 * 1024:
        raise AppError('IMPORT_SOURCE_INVALID', '部署源文档为空或超过30MiB')
    sha = hashlib.sha256(raw).hexdigest()
    document = {'file': path.name, 'file_sha256': sha, 'records': [], 'warnings': [], 'sheets': []}
    customer = re.split(r'项目|系统部署|服务器部署|环境', path.stem)[0]
    if path.stem.startswith('江油市第三人民医院'):customer = '江油市第三人民医院'
    if path.stem.startswith('南充'):customer = '南充二院'
    if path.stem.startswith('演示'):customer = '演示环境'
    if path.suffix.lower() == '.txt':
        content = raw.decode('utf-8-sig')
        lines = content.splitlines()
        headings = {1,8,14,21,29,35,42,52,61,68} if path.name == '南充二院已部署服务情况.txt' else {1}
        starts = [i for i,line in enumerate(lines,1) if i in headings and line.strip()]
        for n,start in enumerate(starts):
            end = starts[n+1]-1 if n+1<len(starts) else len(lines)
            service = lines[start-1].strip() if start != 68 else '数据中心企业号'
            document['records'].append({'service':service,'customer':customer,'fields':_text_fields(lines[start-1:end]),'deployer_names':[], 'reference':{'file':path.name,'file_sha256':sha,'sheet':'文本','row':start},'source':{'lines':lines[start-1:end]}})
        document['sheets'] = [{'name':'文本','nonempty_rows':sum(bool(x.strip()) for x in lines)}]
    else:
        sheets = _sheets(path)
        for sheet in sheets:
            nonempty = sum(any(r) for r in sheet['rows'])
            document['sheets'].append({'name':sheet['name'],'nonempty_rows':nonempty})
            if not nonempty:continue
            layout = _layout(sheet)
            if not layout:
                document['warnings'].append({'sheet':sheet['name'],'code':'UNSTRUCTURED_SHEET_ARCHIVED'})
                continue
            header_i, service_col, mapping, inventory = layout
            initial_count = len(document['records'])
            current_service = ''
            current_fields = {}
            current_people = []
            for i in range(header_i+1,len(sheet['rows'])):
                original = sheet['rows'][i]
                row = sheet['effective'][i]
                if not any(original):continue
                service = text(row[service_col]) if service_col<len(row) else ''
                if inventory and original[0] and not service:
                    service = '服务器资源'
                if service and (service.endswith('配置地址') or service.endswith('启动命令')):
                    suffix='配置地址' if service.endswith('配置地址') else '启动命令'
                    target=service[:-len(suffix)].strip()
                    candidates=[record for record in document['records'][initial_count:] if _same_service(target,record['service'])]
                    # 同一服务多安装时也不能猜：只有唯一明确档案才能归并。
                    if len(candidates)==1:
                        values='\n'.join(text(cell) for col,cell in enumerate(original) if col!=service_col and text(cell))
                        instructions=_instruction_fields(('部署目录：' if suffix=='配置地址' else '启动命令：')+values)
                        record=candidates[0]
                        for field,value in instructions.items():record['fields'][field]=_append_instruction(record['fields'].get(field,''),value)
                        record['source'].setdefault('instruction_supplement_rows',[]).append({'row':i+1,'label':service,'values':original})
                    else:document['warnings'].append({'sheet':sheet['name'],'row':i+1,'code':'INSTRUCTION_SERVICE_UNMATCHED' if not candidates else 'INSTRUCTION_SERVICE_AMBIGUOUS'})
                    continue
                values = {field:row[col] for col,field in mapping.items() if field and col<len(row) and row[col]}
                # Carry service names only across physical continuation rows. Never carry passwords
                # across services; actual merged cells already provide their intentional inheritance.
                if service and (service != current_service or original[service_col] or (inventory and original[0])):
                    current_fields = {}
                    current_people = []
                if service:current_service = service
                if not current_service and inventory:
                    current_service = '服务器资源'
                if not current_service:continue
                remarks='\n'.join(text(row[col]) for col,header in enumerate(sheet['rows'][header_i]) if col<len(row) and re.search(r'备注|说明',text(header)) and text(row[col]))
                inferred=_instruction_fields(remarks)
                for field,value in inferred.items():
                    if not values.get(field):values[field]=value
                current_fields = {**current_fields, **values}
                if inventory and service:current_service = service
                for col,header in enumerate(sheet['rows'][header_i]):
                    if header in ('部署人','部署人员','维护人') and col<len(row) and row[col]:
                        current_people = [v.strip() for v in re.split(r'[,，、;；\n]+',row[col]) if v.strip()]
                document['records'].append({'service':current_service,'customer':customer,'fields':_safe_fields(current_fields),'deployer_names':current_people[:], 'reference':{'file':path.name,'file_sha256':sha,'sheet':sheet['name'],'row':i+1},'source':{'headers':sheet['rows'][header_i],'row':original,'effective_row':row}})
            if len(document['records']) == initial_count:
                document['warnings'].append({'sheet':sheet['name'],'code':'SHEET_WITHOUT_IDENTIFIABLE_SERVICE_ARCHIVED'})
        # No service in an old credentials/remote-only sheet: preserve its full bytes in the archive.
    if not document['records']:
        document['records'].append({'service':'文档安全档案','customer':customer,'fields':{},'deployer_names':[], 'reference':{'file':path.name,'file_sha256':sha,'sheet':'原始文档','row':1},'source':{}})
    for record in document['records']:
        record['status'], basis = _status(record,'已部署' in path.stem)
        record['reference']['status_basis'] = basis
    document['records'][0]['source']['original_document'] = {'encoding':'base64','content':base64.b64encode(raw).decode(),'sha256':sha,'filename':path.name}
    return document


def _project(db, service, report):
    projects = list(db.scalars(select(Project)))
    infra = normalized(service) in INFRA or normalized(service).startswith(('oracle','kettle','odin')) or service == '海豚调度系统'
    name = '基础设施/服务器资源' if infra else service
    exact = [p for p in projects if normalized(p.name)==normalized(name)]
    if exact:return exact[0], 'exact'
    aliases = {normalized(v) for v in ALIASES.get(service,[])}
    matched = [p for p in projects if normalized(p.name) in aliases]
    if len(matched)==1:return matched[0], 'explicit_synonym'
    row = Project(id=uid(),name=name,description='')
    db.add(row);db.flush();report['projects_created'].append(name)
    return row, 'new'


def _customer(db, name):
    rows = list(db.scalars(select(Customer)))
    aliases = {'江油市第三人民医院':'江油三院'}
    canonical = aliases.get(name,name)
    exact = [r for r in rows if normalized(r.name)==normalized(canonical)]
    if exact:return exact[0]
    # Unique geography match is explicit evidence from the document filename; no fuzzy edit distance.
    prefix = re.sub(r'(市|县)?(第三人民医院|人民医院|二院)$','',name)
    candidates = [r for r in rows if len(prefix)>=2 and prefix in r.name]
    if len(candidates)==1:return candidates[0]
    customer = Customer(id=uid(),name=name,description='')
    db.add(customer);db.flush();return customer


def sanitize_public_fields(fields: dict, secrets) -> tuple[dict, list[str]]:
    """返回脱敏副本和已变更字段名；长密码替换子串，短密码仅替换字段全值。

    占位符不是凭据。状态/环境为程序枚举；密码及密文列由专用存储处理。
    调用方负责把原值保存在加密source中，并维护版本、事务和审计。
    """
    values = {value for value in secrets if isinstance(value,str) and value.strip().casefold() not in ('','-','无','n/a')}
    long_values = sorted((value for value in values if len(value)>=4),key=len,reverse=True)
    short_values = {value for value in values if 1<=len(value)<=3}
    result = dict(fields)
    redacted = []
    excluded = {'environment','status','server_password','database_password','server_secret','database_secret','source_secret'}
    for field,value in fields.items():
        if field in excluded or not isinstance(value,str):
            continue
        original = value
        if value in short_values:
            value = '[凭据已隐藏]'
        else:
            for secret in long_values:
                value = value.replace(secret,'[凭据已隐藏]')
        if value != original:
            result[field] = value
            redacted.append(field)
    return result,sorted(redacted)


def import_documents(db, actor, paths) -> dict:
    """管理员显式调用，一次事务；源引用幂等，不更新任何已有人工档案。"""
    require_admin(actor)
    user = db.get(User,actor.id)
    if not user or not user.active:raise AppError('FORBIDDEN','需要有效导入维护人',403)
    key()  # Fail before changing memberships when no safe storage is configured.
    documents = [parse_document(Path(path)) for path in paths]
    third = next((doc for doc in documents if doc['file']=='江油市第三人民医院平台服务器.xls'),None)
    jiangyou = next((doc for doc in documents if doc['file']=='江油项目部署信息.xlsx'),None)
    if third and jiangyou:
        known_ips = {r['fields'].get('server_ip') for r in third['records']} - {None,''}
        shared = known_ips & {r['fields'].get('server_ip') for r in jiangyou['records']}
        if shared:
            for record in jiangyou['records']:
                record['customer'] = '江油市第三人民医院'
                record['source']['customer_match_basis'] = 'server_ip_overlap_with_named_third_hospital_document'
    sensitive_values = sorted({value for document in documents for record in document['records']
                               for field, value in record['fields'].items()
                               if field in ('server_password','database_password') and isinstance(value,str) and value},key=len,reverse=True)
    report = {'created':0,'skipped':0,'redacted_fields':0,'projects_created':[],'files':[],'warnings':[],'matches':[]}
    try:
        # Acquire SQLite write reservation before checking the source key (concurrent runs cannot duplicate).
        from task_center.services import TaskService
        TaskService(db,actor).write_lock()
        existing = {(r.source_reference or {}).get('file_sha256','')+'|'+str((r.source_reference or {}).get('sheet',''))+'|'+str((r.source_reference or {}).get('row','')) for r in db.scalars(select(Deployment))}
        for document in documents:
            created = skipped = 0
            for record in document['records']:
                ref = record['reference']
                source_key = ref['file_sha256']+'|'+ref['sheet']+'|'+str(ref['row'])
                if source_key in existing:
                    skipped+=1;continue
                project, match = _project(db,record['service'],report)
                relationship = db.scalar(select(ProjectMember).where(ProjectMember.project_id==project.id,ProjectMember.user_id==actor.id))
                if match == 'new':
                    db.add(ProjectMember(project_id=project.id,user_id=actor.id,role='manager'))
                elif not relationship or relationship.role != 'manager':
                    raise AppError('FORBIDDEN','既有项目部署导入要求显式项目负责人',403)
                customer = _customer(db,record['customer'])
                if not db.scalar(select(ProjectCustomer.id).where(ProjectCustomer.project_id==project.id,ProjectCustomer.customer_id==customer.id)):
                    db.add(ProjectCustomer(project_id=project.id,customer_id=customer.id))
                deployers=[]
                for name in record['deployer_names']:
                    people=list(db.scalars(select(User).where(User.name==name,User.active.is_(True))))
                    if len(people)==1:
                        person=people[0];deployers.append(person.id)
                        if not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==project.id,ProjectMember.user_id==person.id)):
                            db.add(ProjectMember(project_id=project.id,user_id=person.id,role='member'))
                    else:report['warnings'].append({**ref,'code':'DEPLOYER_NOT_MATCHED'})
                if not record['deployer_names']:report['warnings'].append({**ref,'code':'NO_EXPLICIT_DEPLOYER'})
                db.flush()
                service = DeploymentService(db,actor)
                # Name suffix distinguishes two installs of the same service on one server/path.
                data = {**record['fields'],'project_id':project.id,'customer_id':customer.id,'deployer_ids':deployers,'name':f"{record['service']} · {Path(ref['file']).stem} · {ref['sheet']}:{ref['row']} · {ref['file_sha256'][:8]}"[:200],'status':record['status'],'environment':'test' if record['customer']=='演示环境' else 'production'}
                if not service.manager(project.id):raise AppError('FORBIDDEN','部署导入要求显式项目负责人',403)
                customer_id, ids, owners = service.validate(data,project.id)
                secrets = service.secret_changes(data)
                record['source']['project_match'] = {'source_service':record['service'],'project_name':project.name,'basis':match}
                fields = {k:v for k,v in data.items() if k not in ('project_id','customer_id','deployer_ids','server_password','database_password')}
                # Validate the original typed fields first; credentials repeated in ordinary fields
                # are hidden only after validation, while their originals stay encrypted.
                record['source']['parsed_fields'] = dict(record['fields'])
                fields, redacted = sanitize_public_fields(fields,sensitive_values)
                if redacted:
                    ref = {**ref,'redacted_fields':sorted(redacted)}
                    report['redacted_fields'] += len(redacted)
                link=service.binding(data,project.id)
                row = Deployment(id=uid(),project_customer_id=link.id,project_id=project.id,customer_id=customer_id,customer_key=customer_id or '',deployer_ids=ids,source_reference=ref,source_secret=encrypt(json.dumps(record['source'],ensure_ascii=False)),created_by=actor.id,updated_by=actor.id,**fields,**secrets)
                db.add(row);service.audit(row,'import',data.keys());existing.add(source_key);created+=1
                report['matches'].append({'source_service':record['service'],'project':project.name,'basis':match})
            report['files'].append({'file':document['file'],'records':len(document['records']),'created':created,'skipped':skipped,'sheets':document['sheets']})
            report['warnings'].extend({'file':document['file'],**warning} for warning in document['warnings'])
            report['created']+=created;report['skipped']+=skipped
        db.commit()
    except Exception:
        db.rollback()
        raise
    return report


def backfill_deployment_instructions(db,actor,documents):
    """按原件哈希/工作表/行号补齐实施说明；调用方备份并负责提交。

    不建新档案，不修改原始行、账号凭据、人员、关联或状态。人工密文覆盖值
    始终优先；只填空值或与旧导入值相同的字段，重复执行不推进版本。
    """
    require_admin(actor)
    documents=[item if isinstance(item,dict) else parse_document(Path(item)) for item in documents]
    secrets={value for doc in documents for record in doc['records'] for name,value in record['fields'].items() if name in ('server_password','database_password') and value}
    by_ref={}
    for doc in documents:
        for record in doc['records']:
            ref=record['reference'];ident=(ref.get('file_sha256'),ref.get('sheet'),str(ref.get('row')))
            if ident in by_ref:raise AppError('IMPORT_SOURCE_INVALID','部署来源引用重复，补全已停止')
            by_ref[ident]=record
    from task_center.models import now
    from task_center.services import TaskService
    TaskService(db,actor).write_lock()
    service=DeploymentService(db,actor)
    existing={}
    for row in db.scalars(select(Deployment)):
        ref=row.source_reference or {};ident=(ref.get('file_sha256'),ref.get('sheet'),str(ref.get('row')))
        if ident in by_ref:
            if not service.manager(row.project_id):raise AppError('FORBIDDEN','部署说明补全要求显式项目负责人',403)
            if ident in existing:raise AppError('IMPORT_SOURCE_INVALID','已有部署来源引用重复，补全已停止')
            existing[ident]=row
    report={'matched':len(existing),'unmatched':len(set(by_ref)-set(existing)),'updated':0,'unchanged':0,'filled_fields':{},'skipped_manual':0,'unmatched_instructions':sum(w.get('code') in ('INSTRUCTION_SERVICE_UNMATCHED','INSTRUCTION_SERVICE_AMBIGUOUS') for doc in documents for w in doc.get('warnings',[]))}
    for ident,row in existing.items():
        record=by_ref[ident];source=service.source_data(row);old_parsed=source.get('parsed_fields',{});overrides=source.get('display_overrides',{});changes={}
        for field in sorted(INSTRUCTION_FIELDS):
            value=record['fields'].get(field,'')
            if not value:continue
            current=getattr(row,field) or ''
            if field in overrides:
                report['skipped_manual']+=1;continue
            old=old_parsed.get(field,'')
            safe_old=sanitize_public_fields({field:old},secrets)[0][field]
            if current and current not in (old,safe_old):
                report['skipped_manual']+=1;continue
            safe_value=sanitize_public_fields({field:value},secrets)[0][field]
            if current!=safe_value or old!=value:changes[field]=value
        supplements=record['source'].get('instruction_supplement_rows',[])
        evidence_changed=bool(supplements and source.get('instruction_supplement_rows')!=supplements)
        if not changes and not evidence_changed:
            report['unchanged']+=1;continue
        # 来源解析和补充说明行放回密文，不覆盖原始headers/row/effective_row或整文件。
        source['parsed_fields']={**old_parsed,**changes}
        if supplements:source['instruction_supplement_rows']=supplements
        safe,redacted=sanitize_public_fields(changes,secrets)
        for field,value in safe.items():setattr(row,field,value)
        row.source_secret=encrypt(json.dumps(source,ensure_ascii=False))
        ref=dict(row.source_reference or {})
        if redacted:ref['redacted_fields']=sorted(set(ref.get('redacted_fields',[]))|set(redacted))
        ref['instruction_mapping_version']='explicit_instructions_v1';row.source_reference=ref
        row.version+=1;row.updated_by=actor.id;row.updated_at=now()
        service.audit(row,'instructions.backfill',changes.keys())
        report['updated']+=1
        for field in changes:report['filled_fields'][field]=report['filled_fields'].get(field,0)+1
    db.flush()
    return report
