"""不执行公式、不访问网络的工作簿解析及原始台账归档导入。"""
from collections import Counter
from datetime import date, datetime
import hashlib
import io
import mimetypes
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import secrets
import zipfile
from xml.etree import ElementTree as ET

from openpyxl import load_workbook
from sqlalchemy import select
from task_center.core.errors import AppError
from task_center.models import ARCHIVED_DELIVERY
from task_center.core.security import Principal, hash_password

HEADERS = ['产品名','客户','需求（BUG）描述','状态','涉及端','预计完成时间','优先级','任务创建人','说明文档链接','研发','研发人力预估','研发工作量预估（人/天）','预计开始日期','测试','测试完成日期','实际交付日期','交付负责人签字','需求提出日期','预计上线时间','附件_1','附件_2','问题反馈']
STATUS = {'验收通过':'accepted','公审不通过':'cancelled','公审通过':'todo','需求提出':'draft','开发完成':'pending_review','暂不开发':'paused'}
MAX_SOURCE = 30 * 1024 * 1024


def require_admin(actor: Principal) -> None:
    if actor.role != 'admin' or actor.agent_id:
        raise AppError('FORBIDDEN', '仅管理员可管理导入档案', 403)


def people(value) -> list[str]:
    return list(dict.fromkeys(x.strip() for x in re.split(r'[,，、;；\n]+', str(value or '')) if x.strip()))


def scalar(value):
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def day(value):
    if value in (None, ''):
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


def timestamp(value):
    d = day(value)
    return d + 'T00:00:00+08:00' if d else None


def parse_workbook(path: Path) -> dict:
    """解析全部源行和内嵌图关联，原文仅保存在调用方受控存储中。"""
    path = Path(path)
    try:
        content = path.read_bytes()
        if not content or len(content) > MAX_SOURCE:
            raise AppError('IMPORT_SOURCE_INVALID', '工作簿为空或超过30MiB')
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            if len(infos) > 3000 or sum(i.file_size for i in infos) > 100 * 1024 * 1024:
                raise AppError('IMPORT_SOURCE_INVALID', '工作簿解压大小或条目超限')
            for info in infos:
                parts = PurePosixPath(info.filename).parts
                if '..' in parts or info.filename.startswith('/'):
                    raise AppError('IMPORT_SOURCE_INVALID', '工作簿含非法归档路径')
                if 'vbaproject' in info.filename.lower() or '/embeddings/' in info.filename.lower():
                    raise AppError('IMPORT_SOURCE_INVALID', '工作簿含不支持的嵌入程序')
                if info.filename.endswith(('.xml', '.rels')):
                    xml = archive.read(info)
                    if b'<!DOCTYPE' in xml.upper() or b'<!ENTITY' in xml.upper():
                        raise AppError('IMPORT_SOURCE_INVALID', '工作簿包含禁止的实体声明')
            names = archive.namelist()
            media = [n for n in names if n.startswith('xl/media/') and not n.endswith('/')]
            image_map = {}
            if 'xl/cellimages.xml' in names:
                rels = ET.fromstring(archive.read('xl/_rels/cellimages.xml.rels'))
                targets = {}
                for rel in rels:
                    target = posixpath.normpath(posixpath.join('xl', rel.attrib['Target']))
                    if rel.attrib.get('TargetMode') != 'External' and target in media:
                        targets[rel.attrib['Id']] = target
                root = ET.fromstring(archive.read('xl/cellimages.xml'))
                for pic in root.iter():
                    if pic.tag.rsplit('}',1)[-1]=='pic':
                        props = next((x for x in pic.iter() if x.tag.rsplit('}',1)[-1]=='cNvPr'), None)
                        blip = next((x for x in pic.iter() if x.tag.rsplit('}',1)[-1]=='blip'), None)
                        if props is not None and blip is not None:
                            rid = blip.attrib.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
                            image_map[props.attrib['name']] = targets.get(rid)
        book = load_workbook(io.BytesIO(content), data_only=False, keep_links=False)
        sheet = book.active
        headers = [sheet.cell(1, c).value for c in range(1, 23)]
        if headers != HEADERS or sheet.max_column != 22:
            raise AppError('IMPORT_SOURCE_INVALID', '工作簿列结构与22列台账不符')
        records = []; projects = set(); customers = set(); persons = set()
        original = Counter(); mapped = Counter(); warnings = []; link_count = 0; image_count = 0
        for row in sheet.iter_rows(min_row=2, max_col=22):
            values = [scalar(c.value) for c in row]
            raw_values = dict(zip(headers, values))
            links = [{'cell': c.coordinate, 'column': headers[c.column-1], 'target': c.hyperlink.target, 'location': c.hyperlink.location, 'display': c.hyperlink.display} for c in row if c.hyperlink]
            link_count += len(links)
            images = []; row_warnings = []
            for c in row:
                if isinstance(c.value, str) and 'DISPIMG(' in c.value:
                    match = re.search(r'DISPIMG\(\s*"([^"]+)"', c.value)
                    image_id = match.group(1) if match else ''
                    target = image_map.get(image_id)
                    images.append({'cell': c.coordinate, 'image_id': image_id, 'zip_media': target})
                    if not target:
                        row_warnings.append('内嵌图片引用无法匹配原件：'+c.coordinate)
            image_count += len(images)
            n = None
            if any(values[i] not in (None, '') for i in (0, 1, 2, 3, 7, 9, 13, 16)):
                if not all(str(values[i] or '').strip() for i in (0, 2)):
                    raise AppError('IMPORT_SOURCE_INVALID', f'工作簿第{row[0].row}行缺少产品或需求描述')
                source_status = str(values[3] or '')
                status = next((v for k,v in STATUS.items() if source_status.startswith(k)), None)
                if status is None:
                    raise AppError('IMPORT_SOURCE_INVALID', f'工作簿第{row[0].row}行状态不支持')
                developers = people(values[9]); creators = people(values[7]); testers = people(values[13]); signers = people(values[16])
                try:
                    estimate = int(round(float(values[11] or 0) * 480))
                    if estimate < 0:
                        row_warnings.append('预计人天为负值，预计分钟留0；原值保留待核对')
                        estimate = 0
                except (ValueError, TypeError):
                    raise AppError('IMPORT_SOURCE_INVALID', f'工作簿第{row[0].row}行预计人天无效')
                if status == 'accepted':
                    row_warnings.append('原表已验收；未提供真实验收时间，accepted_at留空')
                for i in (5,12,14,15,17,18):
                    if values[i] not in (None,'') and not day(values[i]):
                        row_warnings.append('日期无法识别，保留原文：'+headers[i])
                n = {'project':str(values[0]).strip(), 'customer':str(values[1] or '').strip(), 'title':str(values[2]).strip(), 'source_status':source_status, 'status':status, 'developers':developers, 'creators':creators, 'testers':testers, 'signers':signers, 'estimated_minutes':estimate, 'priority':'urgent' if str(values[6] or '').startswith('P0') else 'low' if str(values[6] or '').startswith('P2') else 'normal', 'start_date':day(values[12]), 'due_date':day(values[5]), 'test_date':None, 'release_date':day(values[18]), 'actual_test_at':timestamp(values[14]), 'actual_release_at':None, 'actual_delivery_at':timestamp(values[15]), 'source_created_at':timestamp(values[17])}
                projects.add(n['project'])
                if n['customer']: customers.add(n['customer'])
                persons.update(creators+developers+testers+signers)
                original[source_status] += 1; mapped[status] += 1
            record = {'row_number': row[0].row, 'raw': {'values':raw_values, 'hyperlinks':links}, 'normalized':n, 'images':images, 'warnings':row_warnings}
            records.append(record)
            warnings.extend({'row_number':row[0].row,'message':x} for x in row_warnings)
        book.close()
        return {'source_name':path.name,'source_sha256':hashlib.sha256(content).hexdigest(),'source_path':str(path.resolve()),'sheet_name':sheet.title,'headers':headers,'records':records,'media':media,'summary':{'valid_rows':sum(r['normalized'] is not None for r in records),'blank_rows':sum(r['normalized'] is None for r in records),'source_rows':len(records),'projects':sorted(projects),'customers':sorted(customers),'people':sorted(persons),'project_count':len(projects),'customer_count':len(customers),'people_count':len(persons),'source_status_counts':dict(original),'status_counts':dict(mapped),'hyperlinks':link_count,'image_references':image_count,'media_files':len(media),'warnings':warnings}}
    except AppError:
        raise
    except Exception as exc:
        raise AppError('IMPORT_SOURCE_INVALID', '无法读取工作簿或工作簿已损坏') from exc


def store_source(path: Path, data_dir: Path, digest: str) -> str:
    content = Path(path).read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise AppError('IMPORT_SOURCE_CHANGED','工作簿内容已变化，请重新预览')
    key = digest + '.xlsx'
    folder = Path(data_dir)/'imports'; folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder/key
    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise AppError('IMPORT_SOURCE_CHANGED','归档工作簿校验失败')
    else:
        fd = os.open(target, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
        with os.fdopen(fd,'wb') as out: out.write(content)
    return key


def apply_workbook(db, actor: Principal, parsed: dict, data_dir: Path, *, batch_id: str | None = None) -> dict:
    """幂等导入完整源档案；不清库、不派发通知，不补造工时或验收结论。"""
    from task_center.models import (User,Team,TeamMember,Project,ProjectMember,ProjectTeam,Customer,ProjectCustomer,ImportBatch,ImportRow,Task,TaskOwner,TaskCollaborator,PlanVersion,Delivery,TaskEvent,File,TaskFile,uid)
    require_admin(actor)
    existing = db.scalar(select(ImportBatch).where(ImportBatch.source_sha256==parsed['source_sha256']))
    if existing and existing.status=='applied':
        return {'batch_id':existing.id,'summary':existing.summary,'created_task_ids':[],'credentials':[],'idempotent':True}
    if batch_id and (not existing or existing.id != batch_id):
        raise AppError('IMPORT_BATCH_MISMATCH','导入批次与源文件不一致',409)
    source_key = store_source(Path(parsed['source_path']), data_dir, parsed['source_sha256'])
    created_paths=[]; credentials=[]; task_ids=[]
    try:
        # SQLite's first write serializes competing applies before the second idempotency check.
        from sqlalchemy import update
        db.execute(update(User).where(User.id==actor.id).values(active=User.active))
        db.expire_all()
        existing = db.scalar(select(ImportBatch).where(ImportBatch.source_sha256==parsed['source_sha256']))
        if existing and existing.status=='applied':
            if not db.info.get('defer_commit'): db.commit()
            return {'batch_id':existing.id,'summary':existing.summary,'created_task_ids':[],'credentials':[],'idempotent':True}
        batch = existing or ImportBatch(id=uid(),source_name=parsed['source_name'],source_sha256=parsed['source_sha256'],source_url=parsed.get('source_url',''),source_storage_key=source_key,status='preview',summary=parsed['summary'],created_by=actor.id)
        db.add(batch); db.flush()
        team=db.scalar(select(Team).where(Team.name=='成都研发部'))
        if team is None:
            team=Team(id=uid(),name='成都研发部',manager_id=actor.id);db.add(team)
        users={}
        for name in parsed['summary']['people']:
            user=db.scalar(select(User).where(User.username==name))
            if user is None:
                # Existing installations may contain a real account already identified by the same name.
                matches=list(db.scalars(select(User).where(User.name==name,User.role!='admin')))
                if len(matches)>1: raise AppError('IMPORT_IDENTITY_CONFLICT','同名已有账户不唯一，需管理员核对',409)
                user=matches[0] if matches else None
            if user is None:
                from task_center.identity import initial_password
                password=initial_password()
                user=User(id=uid(),username=name,name=name,email=None,password_hash=hash_password(password),must_change_password=True,role='member',active=True)
                db.add(user);credentials.append({'username':name,'name':name,'temp_password':password})
            users[name]=user
        db.flush()
        for user in users.values():
            if not db.scalar(select(TeamMember.id).where(TeamMember.team_id==team.id,TeamMember.user_id==user.id)):
                db.add(TeamMember(team_id=team.id,user_id=user.id,role='member'))
        projects={};customers={}
        for name in parsed['summary']['projects']:
            obj=db.scalar(select(Project).where(Project.name==name))
            if obj is None: obj=Project(id=uid(),name=name);db.add(obj)
            projects[name]=obj
        for name in parsed['summary']['customers']:
            obj=db.scalar(select(Customer).where(Customer.name==name))
            if obj is None: obj=Customer(id=uid(),name=name);db.add(obj)
            customers[name]=obj
        db.flush()
        for project in projects.values():
            if not db.scalar(select(ProjectTeam.id).where(ProjectTeam.project_id==project.id,ProjectTeam.team_id==team.id)):
                db.add(ProjectTeam(project_id=project.id,team_id=team.id))
        row_lookup={r.row_number:r for r in db.scalars(select(ImportRow).where(ImportRow.batch_id==batch.id))}
        files_dir=Path(data_dir)/'files';files_dir.mkdir(parents=True,exist_ok=True)
        media_files={}
        with zipfile.ZipFile(Path(data_dir)/'imports'/source_key) as archive:
            for media in parsed.get('media',[]):
                payload=archive.read(media);key=uid();target=files_dir/key
                fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as out: out.write(payload)
                created_paths.append(target)
                f=File(id=uid(),kind='source',filename=PurePosixPath(media).name,storage_key=key,sha256=hashlib.sha256(payload).hexdigest(),size=len(payload),content_type=mimetypes.guess_type(media)[0] or 'application/octet-stream',shared=True,created_by=actor.id,parse_status='stored',ready=True,evidence=[{'batch_id':batch.id,'zip_media':media}],text='导入原始图片；不自动发送至模型。')
                db.add(f);media_files[media]=f
        db.flush()
        for record in parsed['records']:
            n=record['normalized'];row=row_lookup.get(record['row_number'])
            if row is None:
                row=ImportRow(batch_id=batch.id,row_number=record['row_number'],sheet_name=parsed['sheet_name'],raw={**record['raw'],'images':record['images']},warnings=record['warnings']);db.add(row)
            if n is None: continue
            project=projects[n['project']];customer=customers.get(n['customer'])
            if customer and not db.scalar(select(ProjectCustomer.id).where(ProjectCustomer.project_id==project.id,ProjectCustomer.customer_id==customer.id)):
                db.add(ProjectCustomer(project_id=project.id,customer_id=customer.id,git_branch=''))
            for name in dict.fromkeys(n['creators']+n['developers']+n['testers']+n['signers']):
                user=users[name]
                if not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==project.id,ProjectMember.user_id==user.id)):
                    db.add(ProjectMember(project_id=project.id,user_id=user.id,role='member'))
            estimate=n['estimated_minutes']
            if not isinstance(estimate,int) or estimate<0:raise AppError('IMPORT_SOURCE_INVALID','预计分钟无效')
            fields={'source':{'batch_id':batch.id,'sheet_name':parsed['sheet_name'],'row_number':record['row_number'],'raw':record['raw'],'images':record['images'],'warnings':record['warnings']},'testers':[users[x].id for x in n['testers']],'signers':[users[x].id for x in n['signers']]}
            task=Task(id=uid(),number=f'IMP-{batch.id[:12]}-{record["row_number"]}',title=n['title'],type='requirement',priority=n['priority'],project_id=project.id,owner_team_id=team.id,customer_id=customer.id if customer else None,assignee_id=users[n['developers'][0]].id if n['developers'] else None,acceptor_id=users[n['signers'][0]].id if n['signers'] else None,status=n['status'],source_status=n['source_status'],source_batch_id=batch.id,source_row=record['row_number'],estimated_minutes=estimate,start_date=n['start_date'],due_date=n['due_date'],test_date=n['test_date'],release_date=n['release_date'],actual_test_at=n['actual_test_at'],actual_release_at=n['actual_release_at'],created_by=users[n['creators'][0]].id if n['creators'] else actor.id,description=n['title'],fields=fields,progress=100 if n['status'] in ('pending_review','accepted') else 0)
            if n['source_created_at']:task.created_at=n['source_created_at']
            if n['status']=='accepted':task.completed_at=n['actual_delivery_at']
            db.add(task);db.flush();row.task_id=task.id;task_ids.append(task.id)
            for owner_id in dict.fromkeys([users[name].id for name in n['creators']] or [actor.id]):db.add(TaskOwner(task_id=task.id,user_id=owner_id))
            for name in n['developers'][1:]: db.add(TaskCollaborator(task_id=task.id,user_id=users[name].id))
            db.add(PlanVersion(task_id=task.id,version=1,start_date=task.start_date,due_date=task.due_date,test_date=task.test_date,release_date=task.release_date,reason='原台账导入计划，未补造缺失日期'))
            linked_files=[]
            for image in record['images']:
                f=media_files.get(image['zip_media'])
                if f and f.id not in linked_files:
                    db.add(TaskFile(task_id=task.id,file_id=f.id,shared=True));linked_files.append(f.id)
            links=list(dict.fromkeys(link['target'] for link in record['raw']['hyperlinks'] if link.get('target')))
            if links or linked_files or n['actual_delivery_at']:
                delivery=Delivery(task_id=task.id,version=1,summary=ARCHIVED_DELIVERY,file_ids=[],links=links,created_by=actor.id)
                if n['actual_delivery_at']:
                    delivery.created_at=n['actual_delivery_at']
                else:
                    from sqlalchemy import null
                    delivery.created_at=null()
                db.add(delivery)
            db.add(TaskEvent(task_id=task.id,actor_id=actor.id,action='import.workbook',details={'batch_id':batch.id,'row_number':record['row_number'],'source_status':n['source_status'],'historical':True,'notifications_sent':False}))
        batch.status='applied';batch.summary=parsed['summary'];db.flush()
        if not db.info.get('defer_commit'):db.commit()
        return {'batch_id':batch.id,'summary':batch.summary,'created_task_ids':task_ids,'credentials':credentials,'idempotent':False}
    except Exception:
        db.rollback()
        for p in created_paths:p.unlink(missing_ok=True)
        raise
