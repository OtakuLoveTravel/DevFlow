from types import SimpleNamespace

import pytest
import httpx

from task_center.core.errors import AppError
from task_center.github_reference import github_reference, parse_github_reference, preview_reference
from test_mcp import mcp_db, published_task


@pytest.mark.parametrize('url',[
    'https://github.com.invalid/o/r/issues/7','https://github.com@elsewhere.invalid/o/r/issues/7',
    'http://github.com/o/r/issues/7','https://github.com/o/r/pull/7/files',
    'https://github.com/o/r/issues/0','https://github.com/o/r/issues/%37','https://github.com:81/o/r/issues/7',
])
def test_url_rejects_noncanonical_or_non_github_paths(url):
    with pytest.raises(AppError):
        parse_github_reference(url)


def test_issue_returns_literal_title_and_acceptance_only_from_explicit_section():
    ref=parse_github_reference('https://github.com/DevFlow/Example/issues/7?from=chat#issuecomment-1')
    assert ref['url']=='https://github.com/DevFlow/Example/issues/7'
    def mock(req):
        assert str(req.url)=='https://api.github.com/repos/DevFlow/Example/issues/7'
        assert 'authorization' not in req.headers
        return httpx.Response(200,json={'title':'旧附件不能打开','body':'Bug details\n## 验收标准\n- 旧和新附件都能打开\n## 备注\n不算验收'})
    row=github_reference(ref,transport=httpx.MockTransport(mock))
    assert row['criteria']=='- 旧和新附件都能打开'
    assert row['description'].startswith('Bug details')


def test_pull_links_to_exact_head_and_never_infers_ci():
    ref=parse_github_reference('https://github.com/dev/repo/pull/4')
    def mock(req):
        assert str(req.url).endswith('/pulls/4')
        return httpx.Response(200,json={'title':'Patch','head':{'sha':'a'*40},'merged':True})
    row=github_reference(ref,transport=httpx.MockTransport(mock))
    assert row['commit_url']=='https://github.com/dev/repo/commit/'+'a'*40
    assert 'checks' not in row and 'tests' not in row


def test_no_redirect_and_no_private_read():
    ref=parse_github_reference('https://github.com/dev/repo/issues/4')
    seen=[]
    def redirect(req):
        seen.append(str(req.url))
        return httpx.Response(302,headers={'Location':'http://127.0.0.1/'})
    with pytest.raises(AppError):
        github_reference(ref,transport=httpx.MockTransport(redirect))
    assert seen==['https://api.github.com/repos/dev/repo/issues/4']
    with pytest.raises(AppError):
        github_reference(ref,transport=httpx.MockTransport(lambda _: httpx.Response(404)))


def test_permissions_are_checked_before_any_network(mcp_db,monkeypatch):
    import task_center.github_reference as mod
    task=published_task(mcp_db)
    calls=[]
    monkeypatch.setattr(mod,'github_reference',lambda value:calls.append(value) or value)
    actor=mcp_db['alice']
    url='https://github.com/dev/repo/issues/4'
    with mcp_db['factory']() as db:
        with pytest.raises(AppError):
            preview_reference(mod.Preview(url=url,project_id='p2'),actor,db)
        with pytest.raises(AppError):
            preview_reference(mod.Preview(url=url,project_id='p1',task_id=task['id']),actor,db)
        assert calls==[]
        assert preview_reference(mod.Preview(url=url,project_id='p1'),actor,db)['kind']=='issue'
