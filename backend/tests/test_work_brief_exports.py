"""Same outcome, one task at a time, with raw event details kept after the summary."""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree

from docx import Document
from openpyxl import load_workbook
import pytest

from task_center.integrations.brief_export import export


def data():
    def task(i, title, status, **changes):
        return dict(task_id=str(i), number=f'TC-{i}', title=title, status=status, evidence=[],
                    accepted_at=None, missing=False, risk=None, next_step='continue') | changes

    items = [
        task(1, '=客户导出', 'accepted', accepted_at='2026-12-15T18:00:00Z', next_step='done',
             evidence=[dict(id='source-100', kind='submit', version=2, at='2026-12-15T17:00:00Z')]),
        task(2, '验收资料', 'pending_review', next_step='review'),
        task(3, '日期筛选', 'in_progress', progress=75, due_date='2026-12-17'),
        task(4, '发布说明', 'paused', risk='paused', next_step='resume', missing=True),
    ]
    return dict(start='2026-12-14', end_exclusive='2026-12-21', team=False, cadence='week',
                items=items, standup={'accepted':['TC-1'], 'submitted':['TC-1','TC-2'], 'next':['TC-2','TC-3','TC-4']})


@pytest.mark.parametrize('english', (False,True))
def test_report_and_export_do_not_repeat_submitted_status_under_accepted(english):
    report = data()
    done, current, help_wanted, sources = (('Completed this week','In progress','Needs help','Work records') if english
                                          else ('本周完成','当前进度','需要帮助','工作记录'))
    for txt in (export(report,'txt',english).decode(), '\n'.join(p.text for p in Document(BytesIO(export(report,'docx',english))).paragraphs)):
        summary, proof = txt.split(sources,1)
        assert done in summary and current in summary and help_wanted in summary
        assert 'TC-1' in proof and 'source-100' in proof and 'v2' in proof
        assert 'source-100' not in summary and '2026-12-16' in summary and '75%' in summary
        assert all(summary.count(item['title'])==1 for item in report['items'])
        assert ('Submitted' if english else '已送验') not in summary[summary.index(done):summary.index(current)]
        assert ('Agree on a restart date' if english else '确认何时恢复') in summary
    book = load_workbook(BytesIO(export(report,'xlsx',english)))
    assert book.active['B2'].value == '=客户导出' and book.active['B2'].data_type == 's'
    assert 'source-100' in book.worksheets[-1]['C2'].value
    summary = '\n'.join(str(c.value or '') for row in book.worksheets[1] for c in row)
    assert '日期筛选' in summary and '75%' in summary
    with ZipFile(BytesIO(export(report,'pptx',english))) as deck:
        texts = [''.join(ElementTree.fromstring(deck.read(path)).itertext()) for path in deck.namelist()
                 if path.startswith('ppt/slides/slide') and path.endswith('.xml')]
        assert '75%' in ''.join(texts) and 'source-100' not in ''.join(texts)
        assert all('TC-1, TC-2' not in page for page in texts)


def test_empty_report_and_old_snapshots_without_progress():
    example = data()
    example['items'] = []
    example['standup'] = {}
    assert '没有可以汇报的任务' in export(example,'txt').decode()
    example['items'] = [data()['items'][2]]
    del example['items'][0]['progress']
    text = export(example,'txt').decode()
    assert '日期筛选' in text and '%' not in text
