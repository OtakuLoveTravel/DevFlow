"""可复跑的合成负载，不连接运行中的服务或读取用户数据库。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from math import ceil
import sqlite3
from time import perf_counter, sleep

from task_center.models import TaskEvent
from test_integration_contract import BASE, browser
from test_mcp import mcp_db, published_task
from test_plugin_pairing import login


def test_event_capacity(browser, mcp_db, tmp_path):
    sub = browser.post(BASE, headers=login(browser), json=dict(
        credential_id=mcp_db['credential_id'], project_id='p1')).raise_for_status().json()
    url = BASE + '/' + sub['id'] + '/events'
    auth = {'Authorization': 'Bearer ' + mcp_db['token']}
    task = published_task(mcp_db)
    path = tmp_path / 'mcp.sqlite3'
    with closing(sqlite3.connect(path)) as source:
        def size():
            return source.execute('pragma page_count').fetchone()[0] * source.execute('pragma page_size').fetchone()[0]

        before = size()
        with mcp_db['factory']() as db:
            db.add_all(TaskEvent(task_id=task['id'], actor_id='alice', action='reply') for _ in range(500))
            db.commit()
        backlog = source.execute('SELECT COUNT(*) FROM task_events').fetchone()[0]
        samples = {'pull_ms': [], 'ack_ms': []}

        def timed(key, call):
            start = perf_counter()
            result = call().raise_for_status().json()
            samples[key].append((perf_counter()-start)*1000)
            return result

        def ack(row):
            return browser.post(url+'/'+row['id']+'/ack', headers=auth)

        for _ in range(30):
            rows = timed('pull_ms', lambda: browser.get(url, headers=auth))['items']
            assert len(rows) == 50
            assert timed('ack_ms', lambda: ack(rows[0]))['ok']
        with ThreadPoolExecutor(1) as pool:
            source.execute('BEGIN IMMEDIATE')
            start = perf_counter()
            future = pool.submit(ack, rows[1])
            sleep(.05)
            assert not future.done()
            source.rollback()
            assert future.result(timeout=5).raise_for_status().json()['ok']
            blocked = (perf_counter()-start)*1000
        growth = size()-before
        with closing(sqlite3.connect(tmp_path/'snapshot.sqlite')) as snapshot:
            source.backup(snapshot)
            start = perf_counter()
            with closing(sqlite3.connect(tmp_path/'recovered.sqlite')) as restored:
                snapshot.backup(restored)
                assert restored.execute('pragma integrity_check').fetchone() == ('ok',)
                assert restored.execute('pragma foreign_key_check').fetchall() == []
                assert restored.execute('SELECT COUNT(*) FROM task_events').fetchone()[0] == backlog
                receipts = restored.execute('SELECT COUNT(*) FROM integration_receipts').fetchone()[0]
                assert receipts == 31
                recovery = (perf_counter()-start)*1000
    p95 = {k: round(sorted(v)[ceil(len(v)*.95)-1], 2) for k,v in samples.items()}
    print(json.dumps(dict(p95=p95, blocked_ms=round(blocked,2), backlog=[backlog,backlog-receipts],
                          growth_bytes=growth, recovery_ms=round(recovery,2))))
