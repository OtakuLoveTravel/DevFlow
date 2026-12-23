from types import SimpleNamespace

import pytest
import httpx

from task_center.core.errors import AppError
from task_center.github_reference import acceptance_criteria, github_reference, parse_github_reference, preview_reference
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


def test_issue_preview_keeps_spaced_items_and_wrapped_exceptions():
    ref = parse_github_reference('https://github.com/example/devflow/issues/23')
    body = ('## 验收要求：\r\n\r\n- [ ] 导出全部列，\r\n  但排除内部备注。\r\n'
            '  \r\n- [x] 支持批量\r\n  最多 100 条。\r\n\r\n## 备注\r\n- 内部说明')

    def respond(request):
        return httpx.Response(200, json={'title': '导出', 'body': body})

    preview = github_reference(ref, transport=httpx.MockTransport(respond))
    assert preview['description'] == body
    assert preview['criteria'] == '- [ ] 导出全部列，\n  但排除内部备注。\n- [x] 支持批量\n  最多 100 条。'


@pytest.mark.parametrize('boundary', ['Notes:', '   ### Notes', '   > quoted', '   ~~~txt', '       sample code'])
def test_criteria_keep_numbered_items_but_stop_at_non_list_content(boundary):
    body = ('Definition of Done:\n1. Export\n   only visible rows\n\n\n2) Download\n'
            + boundary + '\n- Not a requirement')
    assert acceptance_criteria(body) == '1. Export\n   only visible rows\n2) Download'


def test_criteria_ignore_examples_until_the_matching_fence_closes():
    body = ('~~~~md\n~~~\n## Acceptance Criteria\n- Example only\n~~~~\n'
            '## Acceptance Criteria\n* Real requirement\n\n+ Also required\n\nNotes:\n- Unrelated')
    assert acceptance_criteria(body) == '* Real requirement\n+ Also required'
    assert acceptance_criteria('Description\n- First\n  only a note\n\n- Second') == ''


def test_criteria_preserve_nested_lists_and_resume_the_parent_qualifier():
    body = ('## 验收标准\n- 导出选中记录\n  1. 表格\n     保留列名\n  2. 文本\n'
            '     - 使用 UTF-8\n\n  两种格式均排除内部备注。\n\n- 允许取消\n\n'
            '其他说明不属于验收条件。\n- 无关条目')
    assert acceptance_criteria(body) == (
        '- 导出选中记录\n  1. 表格\n     保留列名\n  2. 文本\n'
        '     - 使用 UTF-8\n  两种格式均排除内部备注。\n- 允许取消'
    )


def test_criteria_limits_count_items_instead_of_wrapped_lines():
    items = [f'- Requirement {i}\n  only for this project' for i in range(31)]
    assert acceptance_criteria('## 验收标准\n' + '\n\n'.join(items)) == '\n'.join(items[:30])
    assert acceptance_criteria('完成条件\n- ' + '甲' * 4100) == '- ' + '甲' * 3998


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
