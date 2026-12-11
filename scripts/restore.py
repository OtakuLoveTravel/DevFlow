"""离线恢复到新数据卷：python scripts/restore.py BACKUP_DIRECTORY EMPTY_TARGET。"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'/'src'))
from task_center.integrations.operations import restore_backup
if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('用法：python scripts/restore.py <备份目录> <新空数据目录>')
    print(restore_backup(sys.argv[1],sys.argv[2]))
