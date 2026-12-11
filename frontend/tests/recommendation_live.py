"""Opt-in regression: viewing recommendations, then overriding using the normal select."""
import json,time
from pathlib import Path
from playwright.sync_api import sync_playwright
BASE='http://127.0.0.1:8000'
with sync_playwright() as p:
 browser=p.chromium.launch(channel='chrome',headless=True)
 context=browser.new_context(viewport={'width':1440,'height':1100})
 response=context.request.post(BASE+'/api/v1/auth/login',data={'email':'admin@example.local','password':'Admin123!'});assert response.ok,response.text()
 context.set_extra_http_headers({'X-CSRF-Token':response.json()['csrf_token']})
 page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(BASE+'/tasks');page.get_by_role('button',name='新建任务',exact=True).click()
 dialog=page.get_by_role('dialog',name='新建任务',exact=True)
 dialog.locator('.el-form-item').filter(has=page.locator('label',has_text='任务标题')).locator('input').fill('合成推荐覆盖回归-'+str(int(time.time())))
 dialog.get_by_placeholder('技能标签，如 Python、Vue').fill('Python')
 with page.expect_response(lambda r:r.url.endswith('/api/v1/recommendations') and r.request.method=='POST') as recommended:
  dialog.get_by_role('button',name='推荐负责人',exact=True).click()
 result=recommended.value;assert result.ok,result.text();rows=result.json();assert rows,rows
 recid=rows[0]['recommendation_id']
 # Deliberately do NOT click any candidate's "选择" button.
 field=dialog.locator('.el-form-item').filter(has=page.locator('label',has_text='主负责人'))
 field.locator('.el-select').click();page.get_by_role('option',name='林悦',exact=True).last.click()
 with page.expect_response(lambda r:r.url.endswith('/api/v1/tasks') and r.request.method=='POST') as created:
  dialog.get_by_role('button',name='保存草稿',exact=True).click()
 response=created.value;assert response.ok,response.text();payload=response.request.post_data_json
 assert payload['recommendation_id']==recid,payload
 assert payload['assignee_id']=='bob',payload
 task=response.json();events=context.request.get(BASE+f"/api/v1/tasks/{task['id']}/events").json()
 selection=[e for e in events if e['action']=='recommendation_selection'];assert selection,events
 assert selection[-1]['details']['recommendation_id']==recid,selection
 assert selection[-1]['details']['selected_user_id']=='bob',selection
 assert not errors,errors
 output={'task_id':task['id'],'recommendation_id':recid,'selected_user_id':payload['assignee_id'],'audit':selection[-1]['details'],'browser_errors':errors}
 directory=Path('.agent-tmp/implementation/browser');directory.mkdir(parents=True,exist_ok=True)
 (directory/'recommendation-override.json').write_text(json.dumps(output,ensure_ascii=False,indent=2));print(json.dumps(output,ensure_ascii=False,indent=2))
 browser.close()
