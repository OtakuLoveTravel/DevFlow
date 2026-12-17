import pytest
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.service import dispatch
from test_mcp import mcp_db, published_task
from test_plugin_workbench import board, intent, key, web, login


def test_plugin_receipt_never_confirms_and_is_bound_to_the_original_pairing(mcp_db, web):
    task = published_task(mcp_db, human_confirm=False)
    token = key(mcp_db)
    row = next(item for item in board(token)['items'] if item['id']==task['id'])
    pending = intent(token,row,'authorize')
    args = {'intent_id':pending['id']}
    review = dispatch(token,'get_task_confirmation',args)['data']
    assert review['status']=='pending' and review['action']=='authorize'
    assert review['number']==row['number'] and review['version']==row['version']
    wrong_device = key(mcp_db)
    with pytest.raises(AppError) as not_mine:
        dispatch(wrong_device,'get_task_confirmation',args)
    assert not_mine.value.code=='NOT_FOUND'
    path = '/api/v1/workbench/intents/'+pending['id']+'/confirm'
    assert web.post(path,json={},headers={'Authorization':'Bearer '+token}).status_code==401
    assert dispatch(token,'get_task_confirmation',args)['data']['status']=='pending'
    csrf=login(web)
    result=web.post(path,json={'ai_instructions':'仅验证此合成任务'},headers=csrf)
    assert result.status_code==200
    assert dispatch(token,'get_task_confirmation',args)['data']['status']=='confirmed'
