"""网页本人签发互斥的个人范围。独立凭证不参与原团队插件配对和换权。"""
import secrets
from sqlalchemy import select

from task_center.devices import device_for
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import credential_expiry,credential_expired,token_digest
from task_center.models import uid
from task_center.opc import events
from task_center.opc.contract import MODES
from task_center.opc.execution import require
from task_center.opc.goals import Goals,missing
from task_center.opc.models import Goal,Material,Reservation
from task_center.opc.service import _version


class Connections(Goals):
    def _owned(self):
        return select(AgentCredential).where(AgentCredential.user_id==self.actor.id,
            AgentCredential.created_by==self.actor.id,AgentCredential.id.startswith("opc-"))

    def _public(self,k):
        d=device_for(self.db,k)
        return dict(id=k.id,name=k.name,scopes=k.scopes,created_at=k.created_at,expires_at=k.expires_at,
                    active=k.active and not credential_expired(k),material_count=len(k.source_file_ids),
                    device=dict(id=d.id,client=d.client,version=d.version,enabled=d.enabled,
                                last_seen_at=d.last_seen_at) if d else None)

    def listing(self,space_id):
        self.require(space_id,active=False)
        return dict(items=[self._public(row) for row in self.db.scalars(
            self._owned().order_by(AgentCredential.created_at.desc()))])

    def create(self,space_id,data):
        with self._transaction():
            sp=self.require(space_id)
            receipt=self._receipt("connection",data.request_id,space_id,data.model_dump())
            if receipt.result_id:
                key=self.db.scalar(self._owned().filter_by(id=receipt.result_id))
                if not key:
                    missing()
                return self._public(key)
            _version(sp.version,data.expected_version)
            require(data.confirmed,"OWNER_CONFIRMATION","请确认连接范围和有效期")
            refs=set(data.material_ids)
            if refs:
                actual=set(self.db.scalars(select(Material.id).where(Material.space_id==sp.id,Material.id.in_(refs))))
                require(data.mode=="execute" and refs==actual,"MATERIAL_SCOPE","仅可限定本人空间的执行材料")
            token="tc_agent_"+secrets.token_urlsafe(36)
            key=AgentCredential(id="opc-"+uid(),name=data.name,created_by=self.actor.id,user_id=self.actor.id,
                scopes=MODES[data.mode],token_hash=token_digest(token),project_ids=[sp.project_id],all_projects=False,
                task_types=["document"],source_file_ids=sorted(refs),
                expires_at=credential_expiry(dict(expires_in_days=data.expires_in_days)))
            self.db.add(key)
            self.db.flush()
            self._save(receipt,sp.id,key.id)
            return dict(**self._public(key),token=token)

    def revoke(self,space_id,key_id,data):
        from task_center.opc.schedule import release_pending
        with self._transaction():
            space=self.require(space_id,active=False)
            key=self.db.scalar(self._owned().filter_by(id=key_id))
            if not key:
                missing()
            receipt=self._receipt("unlink",data.request_id,key.id,space.id,data.expected_version)
            if not receipt.result_id:
                _version(space.version,data.expected_version)
                key.active=False
                d=device_for(self.db,key)
                if d:
                    d.enabled=False
                    for goal in self.db.scalars(select(Goal).join(Reservation,Reservation.slot_goal==Goal.id)
                                                .where(Reservation.device_id==d.id,Goal.space_id==space.id)):
                        release_pending(self.db,goal,"device_unavailable")
                        events.enqueue(self.db,goal,"device_revoked",receipt.id)
                self._save(receipt,space.id,key.id)
            return self._public(key)
