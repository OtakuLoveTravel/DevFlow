"""Device-signed user presence for Codex approvals. The MCP bearer alone never applies."""
import hashlib
import hmac
import json
import secrets
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit
from datetime import datetime, timedelta, timezone
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select

from task_center.agent_subscription import public_base
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations.records import Setting
from task_center.models import AuditEvent, User

router = APIRouter(prefix='/plugin-approval', tags=['设备本人确认'])
_KEY = 'native_approval_key:'
_CHALLENGE = 'native_approval_challenge:'
ACTIONS = {'publish':'发布任务','accept':'验收通过','reject':'退回交付','return_accepted':'已验收任务退回',
           'authorize':'授权 AI 执行','revoke':'撤销执行授权','start_here':'授权在此会话领取',
           'resume_here':'授权本会话接手','authorize_relay':'授权自动接力',
           'rename_project':'项目改名','rename_team':'团队改名','set_model_timeout':'修改全局模型超时'}


def _time():
    return datetime.now(timezone.utc)


def public_key(value):
    try:
        raw=bytes.fromhex(value)
        if len(raw)!=65 or raw[0]!=4:
            raise ValueError()
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),raw)
    except (TypeError,ValueError):
        raise AppError('VALIDATION_ERROR','本机确认公钥无效',422) from None


def origin_tuple(value):
    try:
        url=urlsplit(value)
        return url.scheme,(url.hostname or '').lower(),url.port or (443 if url.scheme=='https' else 80)
    except ValueError:
        return None


def lan_http(value):
    origin=origin_tuple(value)
    if not origin or origin[0]!='http':
        return False
    host=origin[1]
    if host=='localhost':
        return True
    try:
        ip=ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or (ip.version==4 and any(ip in ip_network(net) for net in (
        '10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')))


def matching_origin(request,base):
    approved=origin_tuple(base)
    return approved is not None and origin_tuple(str(request.url))==approved


def fingerprint(value):
    public_key(value)
    return hashlib.sha256(bytes.fromhex(value)).hexdigest()[:24]


def register(db, credential_id, value, *, allow_http=False):
    mark=fingerprint(value)
    origin=public_base()
    if not (origin.startswith('https://') or allow_http and lan_http(origin)):
        raise AppError('FORBIDDEN','仅允许 HTTPS 或显式确认的可信内网 HTTP 配对',403)
    if not credential_id.startswith('pair_') or db.get(Setting,_KEY+credential_id):
        raise AppError('FORBIDDEN','仅可在首次配对时登记本人确认公钥',403)
    db.add(Setting(key=_KEY+credential_id,value={'public_key':value,'origin':origin,
                                                 'http_confirmed':allow_http,'fingerprint':mark}))


def enrolled(db, credential):
    if not (credential.id.startswith('pair_') and credential.name=='DevFlow · codex' and
            'workbench:read' in credential.scopes):
        return False
    row=db.get(Setting,_KEY+credential.id)
    if not row:
        return False
    base=public_base()
    if base.startswith('https://'):
        return row.value.get('origin',base)==base and not row.value.get('http_confirmed',False)
    return lan_http(base) and row.value.get('origin')==base and row.value.get('http_confirmed') is True


class Operation(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    kind:Literal['task','batch','workspace']
    intent_id:str=Field(pattern=r'^[a-f0-9]{64}$')
    decision:dict=Field(default_factory=dict,max_length=4)


class Proof(Operation):
    nonce:str=Field(pattern=r'^[a-f0-9]{64}$')
    signature:str=Field(pattern=r'^[a-f0-9]{128,160}$')


def _identity(request,db):
    from task_center.entrypoints.mcp.server import bearer
    from task_center.entrypoints.mcp.service import authenticate
    from task_center.devices import check_interactive_device
    if not matching_origin(request,public_base()) or request.headers.get('origin') is not None:
        raise AppError('FORBIDDEN','仅允许本机桥接向原配对地址提交设备签名',403)
    credential,actor=authenticate(db,bearer(request.headers),mcp=True)
    if not enrolled(db,credential) or not actor.project_ids:
        raise AppError('FORBIDDEN','此连接未配置本机确认',403)
    check_interactive_device(db,credential)
    return credential,actor,principal_for_user(db.get(User,actor.id))


def _prepare(db,credential,human,body):
    from task_center import feature08, feature09, workbench
    from task_center.entrypoints.mcp.models import AgentCredential
    from pydantic import ValidationError
    if body.kind=='task':
        row=workbench._browser_intent(db,human,body.intent_id,by_relay=False)
        if not row or row.credential_id!=credential.id:
            raise AppError('NOT_FOUND','找不到本连接发起的请求',404)
        task,delivery=workbench._validate(db,row,human)
        allowed = {'authorize':{'ai_instructions'},'reject':{'reason'},'return_accepted':{'reason'}}.get(row.action,set())
        if set(body.decision)-allowed:
            raise AppError('VALIDATION_ERROR','本次操作不接受额外确认参数',422)
        # Exact raw input matters for operations that forbid extra decision keys.
        try:
            decision=workbench.Decision.model_validate(body.decision)
        except ValidationError:
            raise AppError('VALIDATION_ERROR','本人确认参数不正确',422) from None
        if row.action=='authorize_relay':
            raise AppError('FORBIDDEN','跨会话自动接力仍须在 DevFlow 核对设备与工作区',403)
        details={'action':row.action,'number':task['number'],'title':task['title'],
                 'version':row.expected_version,'delivery':delivery['version'] if delivery else None,'decision':body.decision}
        require_text = ((row.action in ('reject','return_accepted') and decision.reason) or
                        (row.action=='authorize' and decision.ai_instructions))
        if row.action in ('reject','return_accepted','authorize') and not str(require_text or '').strip():
            raise AppError('VALIDATION_ERROR','请填写授权范围或退回理由',422)
        summary=f"{ACTIONS.get(row.action,row.action)}：{task['number']} · {task['title']} · v{row.expected_version}"
        if details['delivery'] is not None:
            summary+=f" · 交付 v{details['delivery']}"
        if require_text:
            summary+=' · '+str(require_text)
        return details,summary,lambda:workbench._confirm_intent(db,human,body.intent_id,decision,by_relay=False)
    if body.decision:
        raise AppError('VALIDATION_ERROR','此请求不允许额外确认参数',422)
    if body.kind=='batch':
        row,key=feature08._entry(db,human,body.intent_id)
        if key.id!=credential.id or row.consumed_at:
            raise AppError('INTENT_CLOSED','不是本连接请求，或已处理',410)
        preview=feature08._preview(db,key,human,row.tasks)
        if preview['count']>10:
            raise AppError('VALIDATION_ERROR','本机确认最多 10 项；更多请使用网页确认',422)
        numbers='、'.join(f"{item['number']} v{item['version']}" for item in preview['items'])
        return preview,'批量发布 '+str(preview['count'])+' 条草稿：'+numbers,lambda:feature08.apply_batch(db,human,body.intent_id)
    row=feature09._entry(db,human,body.intent_id)
    if row.value['credential_id']!=credential.id:
        raise AppError('NOT_FOUND','找不到本连接发起的请求',404)
    key=db.get(AgentCredential,credential.id)
    change,_=feature09.assess(db,key,human,row.value['change'])
    summary=f"{ACTIONS[change['action']]}：{change['expected']} → {change['value']}"
    return change,summary,lambda:feature09.apply_change(db,human,body.intent_id)


def _message(credential,body,nonce,expiry,details,summary):
    # The very same byte string is displayed by the native helper and verified here.
    # Reject overlong or ambiguous combinations rather than displaying only a prefix.
    summary=' '.join(summary.split())
    if len(summary)>220 or any(ord(ch) in (0x202a,0x202b,0x202c,0x202d,0x202e,0x2066,0x2067,0x2068,0x2069) for ch in summary):
        raise AppError('VALIDATION_ERROR','确认摘要过长或含不安全字符，请使用网页确认',422)
    payload=dict(site=public_base(),purpose='DevFlow native approval v1',credential=credential.id,nonce=nonce,
                 expires_at=expiry,kind=body.kind,intent_id=body.intent_id,summary=summary,details=details)
    return json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def _digest(message):
    return hashlib.sha256(message.encode()).hexdigest()


@router.post('/challenge')
def challenge(body:Operation,request:Request,db=Depends(get_db)):
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    credential,_,human=_identity(request,db)
    details,summary,_=_prepare(db,credential,human,body)
    now=_time()
    pending=Setting.key.startswith(_CHALLENGE,autoescape=True)
    db.execute(delete(Setting).where(pending,Setting.value['expiry'].as_string()<=now.isoformat()))
    count=db.scalar(select(func.count()).select_from(Setting).where(pending,Setting.value['credential'].as_string()==credential.id))
    if count>=6:
        raise AppError('RATE_LIMITED','待确认请求过多，请稍后重试',429)
    nonce=secrets.token_hex(32)
    expiry=(now+timedelta(seconds=120)).isoformat()
    message=_message(credential,body,nonce,expiry,details,summary)
    db.add(Setting(key=_CHALLENGE+nonce,value={'credential':credential.id,'expiry':expiry,'hash':_digest(message)}))
    db.commit()
    return {'nonce':nonce,'message':message}


@router.post('/confirm')
def confirm(body:Proof,request:Request,db=Depends(get_db)):
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    credential,_,human=_identity(request,db)
    record=db.get(Setting,_CHALLENGE+body.nonce)
    if not record or record.value['credential']!=credential.id or record.value['expiry']<=_time().isoformat():
        raise AppError('INTENT_CLOSED','本机确认已使用或过期，请重新发起',410)
    details,summary,apply=_prepare(db,credential,human,body)
    message=_message(credential,body,body.nonce,record.value['expiry'],details,summary)
    if not hmac.compare_digest(_digest(message),record.value['hash']):
        raise AppError('VERSION_CONFLICT','操作内容已变化，请重新确认',409)
    key=public_key(db.get(Setting,_KEY+credential.id).value['public_key'])
    try:
        key.verify(bytes.fromhex(body.signature),message.encode(),ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature,ValueError):
        raise AppError('FORBIDDEN','设备本人确认签名无效',403) from None
    db.delete(record)
    db.add(AuditEvent(actor_id=human.id,action='plugin.native_confirmation',
                      details={'credential_id':credential.id,'kind':body.kind,'intent_digest':_digest(body.intent_id)}))
    apply()  # Each existing action validates again and commits once under this write lock.
    return {'status':'confirmed','kind':body.kind}
