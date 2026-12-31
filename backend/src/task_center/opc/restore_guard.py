"""离线演练只检查候选程序的隔离代码与迁移，不导入、启动或写入候选程序。"""
import ast
from pathlib import Path

from task_center.core.errors import AppError


def compatible(conn,target_backend,revision):
    names={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    # 即使专用映射损坏，带保留前缀的旧业务行也不能退给不理解隔离的程序。
    private=any(table in names and conn.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone()
                for table in ("opc_spaces","opc_pilots","opc_goals","opc_controls","opc_space_limits"))
    for table,prefix in (("projects","opc:p:"),("teams","opc:t:"),("customers","opc:c:")):
        if not private and table in names:
            private=bool(conn.execute("SELECT 1 FROM "+table+" WHERE substr(id,1,6)=? LIMIT 1",(prefix,)).fetchone())
    if not private and "tasks" in names:
        fields={r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        for field,prefix in (("project_id","opc:p:"),("owner_team_id","opc:t:"),("customer_id","opc:c:")):
            if field in fields and conn.execute("SELECT 1 FROM tasks WHERE substr("+field+",1,6)=? LIMIT 1",
                                                (prefix,)).fetchone():
                private=True
                break
    if not private:
        return
    here=Path(__file__).resolve().parent
    backend=Path(target_backend) if target_backend is not None else here.parents[2]
    app=backend/"src/task_center"
    try:
        # 不能仅凭命令行自报版本。当前恢复工具只放行同版隔离实现或同版程序本身。
        same=(app/"opc/scope.py").read_bytes()==(here/"scope.py").read_bytes()
        models=ast.parse((app/"models.py").read_text(encoding="utf-8"))
        hooked=any(isinstance(n,ast.ImportFrom) and n.module=="task_center.opc" and
                   any(alias.name=="scope" for alias in n.names) for n in models.body)
        definitions=(app/"opc/models.py").read_text(encoding="utf-8")
        recognized=all(name in definitions for name in names if name.startswith("opc_"))
        revisions={n.value.value for file in (backend/"migrations/versions").glob("*.py")
                   for n in ast.parse(file.read_text(encoding="utf-8")).body
                   if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=="revision" for x in n.targets)
                   and isinstance(n.value,ast.Constant)}
        if same and hooked and recognized and "0068" in revisions and (not revision or revision in revisions):
            return
    except (OSError,SyntaxError,ValueError):
        pass
    raise AppError("OPC_INCOMPATIBLE","恢复卷含个人数据，目标程序的空间隔离或迁移未核实，拒绝发布副本",409)
