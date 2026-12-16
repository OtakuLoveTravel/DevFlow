"""消息与规则持久层。事件表只引用业务事件，不复制正文。"""
from sqlalchemy import Boolean, Column, DDL, Integer, JSON, String, UniqueConstraint, event
from task_center.core.database import Base
from task_center.integrations.activity_store import Activity
from task_center.models import now, pk


class FlowRef(Base):
    __tablename__ = 'flow_refs'
    __table_args__ = {'sqlite_autoincrement': True}
    seq = Column(Integer, primary_key=True)
    event_id = Column(String, unique=True, nullable=False)


# create_all 在测试库和新建库执行。既有库由 0033 安装相同触发器。
event.listen(Base.metadata, 'after_create', DDL("""
CREATE TRIGGER IF NOT EXISTS index_task_event AFTER INSERT ON task_events
BEGIN INSERT INTO flow_refs(event_id) VALUES (NEW.id); END
""").execute_if(dialect='sqlite', callable_=lambda ddl, target, bind, **kw:
    bind.dialect.has_table(bind, 'task_events') and bind.dialect.has_table(bind, 'flow_refs')))


class InboxState(Base):
    __tablename__ = 'inbox_states'
    user_id = Column(String, primary_key=True)
    key = Column(String, primary_key=True)
    value = Column(JSON, nullable=False)


class Rule(Base):
    __tablename__ = 'message_rules'
    id = pk()
    owner = Column(String, nullable=False)
    spec = Column(JSON, nullable=False)
    enabled = Column(Boolean, default=True, nullable=False)
    version = Column(Integer, default=1, nullable=False)


class RuleRun(Base):
    __tablename__ = 'message_runs'
    __table_args__ = (UniqueConstraint('rule_id', 'slot'),)
    id = pk()
    rule_id = Column(String, nullable=False)
    slot = Column(String, nullable=False)
    status = Column(String, nullable=False)
    tasks = Column(JSON, nullable=False)
    created_at = Column(String, default=now, nullable=False)


# F06 在 0034 建表，ORM 监听器与活动写入共用连接，避免 0033 提前依赖后续表。


@event.listens_for(Activity, 'after_insert')
@event.listens_for(Activity, 'after_update')
def index_activity(mapper, connection, activity):
    from sqlalchemy.dialects.sqlite import insert
    connection.execute(insert(FlowRef).values(
        event_id=f'activity:{activity.id}:{activity.version}').on_conflict_do_nothing())
