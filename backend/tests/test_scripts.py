import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import pytest

@pytest.mark.parametrize('configured,exported,expected',[(None,None,'1'),('0',None,'0'),('0','1','1'),('1','0','0')])
def test_dev_entry_respects_explicit_production_mode(tmp_path,configured,exported,expected):
    root=Path(__file__).resolve().parents[2]
    (tmp_path/'scripts').mkdir();shutil.copy2(root/'scripts'/'dev.sh',tmp_path/'scripts'/'dev.sh')
    binaries=tmp_path/'bin';binaries.mkdir()
    for name in ('uv','npm'):
        path=binaries/name;path.write_text('#!/bin/sh\nexit 0\n');path.chmod(0o755)
    python=tmp_path/'.venv'/'bin'/'python';python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\nif [ "$1" = "-c" ]; then exec '+shlex.quote(sys.executable)+' "$@"; else printf "%s\\n" "$TASK_CENTER_SEED_DEMO"; fi\n');python.chmod(0o755)
    if configured is not None:(tmp_path/'.env').write_text('TASK_CENTER_SEED_DEMO='+configured+'\n')
    env=dict(os.environ);env.pop('TASK_CENTER_SEED_DEMO',None);env['PATH']=str(binaries)+os.pathsep+env['PATH']
    if exported is not None:env['TASK_CENTER_SEED_DEMO']=exported
    result=subprocess.run(['bash',str(tmp_path/'scripts'/'dev.sh')],env=env,text=True,capture_output=True,check=True)
    assert result.stdout.strip()==expected,result.stdout+result.stderr
