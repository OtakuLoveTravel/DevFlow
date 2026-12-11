#!/usr/bin/env python3
"""导入受控部署文档；必须显式指定目标数据库和--apply，不主动连接外部系统。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'/'src'))
from task_center.core.security import principal_for_user
from task_center.deployment_import import import_documents, parse_document
from task_center.models import User


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path('项目部署情况'))
    parser.add_argument('--database',type=Path,help='已迁移到0011的目标SQLite文件（必须显式指定）')
    parser.add_argument('--actor-name',default='罗章成')
    parser.add_argument('--apply',action='store_true',help='执行事务写入；默认仅内存解析和安全计数')
    parser.add_argument('--report',type=Path,default=Path('.agent-tmp/project-workflow/deployment-import-report.md'))
    args=parser.parse_args()
    paths=sorted(p for p in args.source.iterdir() if p.suffix.lower() in ('.xlsx','.xls','.txt'))
    if not paths:parser.error('源目录没有可识别的部署文档')
    if args.apply:
        if not args.database or not args.database.is_file():parser.error('--apply需要显式指定存在的--database')
        engine=create_engine('sqlite:///'+str(args.database.resolve()))
        with Session(engine) as db:
            users=list(db.scalars(select(User).where(User.name==args.actor_name,User.active.is_(True))))
            if len(users)!=1:parser.error('未找到唯一有效导入维护人')
            report=import_documents(db,principal_for_user(users[0]),paths)
        engine.dispose()
    else:
        documents=[parse_document(path) for path in paths]
        report={'created':0,'skipped':0,'redacted_fields':0,'files':[{'file':d['file'],'records':len(d['records']),'sheets':d['sheets']} for d in documents],'warnings':[{'file':d['file'],**w} for d in documents for w in d['warnings']],'matches':[],'projects_created':[]}
    lines=['# 部署文档导入对账','',f"模式：{'事务写入完成' if args.apply else '仅隔离解析，未写入数据库'}。",'',f"文件：{len(paths)}；来源记录：{sum(f['records'] for f in report['files'])}；新增：{report['created']}；幂等跳过：{report['skipped']}。",'', '## 文件覆盖','', '| 文件 | 记录 | 工作表及非空行数 |','| --- | ---: | --- |']
    for f in report['files']:
        sheets='；'.join(f"{s['name']}（{s['nonempty_rows']}）" for s in f['sheets'])
        lines.append(f"| {f['file']} | {f['records']} | {sheets} |")
    lines+=['','原始文件完整字节均在该文件首条新增记录的source_secret中加密归档（仅受控服务端归档，不通过来源查看接口回传完整原件）；各记录同时加密保留原始行/有效合并单元格及表头或文本段。source_reference仅包含文件名、SHA-256、表名、行号、固定状态依据与已脱敏字段名。无明确部署人员的记录保留空人员清单；不把服务器账号或文档作者认定为员工。','', '## 项目匹配','']
    for service,project,basis in sorted({(m['source_service'],m['project'],m['basis']) for m in report['matches']}):
        lines.append(f'- {service} → {project}（{basis}）')
    lines+=['', '## 未识别及人工确认告警','']
    counts=Counter(w['code'] for w in report['warnings'])
    lines += [f'- {code}：{count}条。' for code,count in sorted(counts.items())] or ['- 无。']
    lines+=['',f"普通字段凭据重复值已脱敏（长密码替换子串，1至3字符非占位密码仅字段全值匹配）：{report['redacted_fields']}个字段（来源原值仅在密文中保留）。",'', '未执行SSH、数据库远程连接、邮件、LLM及服务重启。状态依据原部署清单或明确停用/待部署说明，未进行在线探测；未推断上线日期；来源没有明确部署人员时，需要负责人后续补录。','']
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text('\n'.join(lines))
    print(json.dumps({'files':len(paths),'records':sum(f['records'] for f in report['files']),'created':report['created'],'skipped':report['skipped'],'warning_counts':dict(counts),'redacted_fields':report['redacted_fields'],'report':str(args.report)},ensure_ascii=False))


if __name__=='__main__':
    try:main()
    except Exception:
        # Source data may appear in parser/SQL validation exceptions; never dump tracebacks or values.
        print('部署导入失败，事务已回滚；请检查源文件格式、目标迁移、维护人权限与加密密钥配置。',file=sys.stderr)
        sys.exit(1)
