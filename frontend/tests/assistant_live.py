"""Opt-in browser regression against an explicitly configured local demo service."""
import json
import os
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE=os.getenv('TASK_CENTER_TEST_URL','http://127.0.0.1:8000')
ARTIFACTS=Path('.agent-tmp/implementation/browser');ARTIFACTS.mkdir(parents=True,exist_ok=True)

def run():
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome',headless=True)
        context=browser.new_context(viewport={'width':1500,'height':1100})
        response=context.request.post(BASE+'/api/v1/auth/login',data={'email':'admin@example.local','password':'Admin123!'})
        assert response.ok,response.text()
        csrf=response.json()['csrf_token'];context.set_extra_http_headers({'X-CSRF-Token':csrf})
        existing=context.request.get(BASE+'/api/v1/conversations').json()
        reusable=None
        for item in existing:
            if item.get('title','').startswith('前端草稿编辑验收-'):
                candidate=context.request.get(BASE+f"/api/v1/conversations/{item['id']}").json()
                if len(candidate.get('drafts',[]))==1 and candidate['drafts'][0]['status']=='draft':
                    reusable=candidate;break
        if reusable:
            conv=reusable;cid=conv['id'];title=conv['title']
        else:
            title='前端草稿编辑验收-'+str(int(time.time()))
            response=context.request.post(BASE+'/api/v1/conversations',data={'title':title,'project_id':'project-platform','owner_team_id':'team-dev'})
            assert response.ok,response.text()
            cid=response.json()['id']
            response=context.request.post(BASE+f'/api/v1/conversations/{cid}/messages',data={'content':'这是独立的合成浏览器测试。请调用draft_tasks工具只创建一张development类型草稿，title为“合成导出文档检查”，description为“核对合成导出文档是否保留筛选条件”，acceptance_criteria为“Word和Excel均包含生成时间及筛选范围”，负责人alice，验收人admin，交付物为“检查记录与测试证据”。无附件，无需引用页码。只保存草稿，不发布。','request_id':'ui-draft-'+str(int(time.time()))})
            assert response.ok,response.text()
            rid=response.json()['run_id']
            response=context.request.get(BASE+f'/api/v1/conversations/{cid}/runs/{rid}/events',timeout=180000)
            assert response.ok,response.text()
            conv=context.request.get(BASE+f'/api/v1/conversations/{cid}').json()
            assert len(conv['drafts'])==1,conv
        draft=conv['drafts'][0]
        page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(BASE+'/assistant');page.get_by_role('button',name=title,exact=False).click()
        page.get_by_role('button',name='查看与修改',exact=True).click()
        dialog=page.get_by_role('dialog',name='编辑任务草稿',exact=True)
        edited_title='人工确认：导出文档检查-'+str(int(time.time()))
        dialog.locator('.el-form-item').filter(has=page.locator('label',has_text='任务标题')).locator('input').fill(edited_title)
        dialog.locator('.el-form-item').filter(has=page.locator('label',has_text='交付物 / 产出要求')).locator('textarea').fill('人工确认的检查记录与测试证据')
        for label,option in [('主负责人','陈晨'),('验收人','组织管理员')]:
            field=dialog.locator('.el-form-item').filter(has=page.locator('label',has_text=label));field.locator('.el-select').click();page.get_by_role('option',name=option,exact=True).last.click()
        with page.expect_response(lambda r:'/api/v1/drafts/' in r.url and r.request.method=='PATCH') as patched:
            dialog.get_by_role('button',name='保存草稿',exact=True).click()
        result=patched.value;assert result.ok,result.text()
        patch=result.request.post_data_json['patch'];assert 'project_id' not in patch and 'owner_team_id' not in patch,patch
        assert 'description' not in patch,patch
        page.get_by_text(edited_title,exact=True).wait_for()
        saved=context.request.get(BASE+f'/api/v1/conversations/{cid}').json()['drafts'][0]
        assert saved['title']==edited_title,saved
        assert 'title' in saved['locked_fields'] and 'description' not in saved['locked_fields'],saved['locked_fields']
        page.locator('.draft-card').filter(has_text=edited_title).locator('.el-checkbox').click()
        with page.expect_response(lambda r:r.url.endswith('/api/v1/drafts/publish') and r.request.method=='POST') as published:
            page.get_by_role('button',name='发布选中 1',exact=True).click()
        publication=published.value;assert publication.ok,publication.text()
        body=publication.json();items=body if isinstance(body,list) else body.get('results',[])
        assert items and items[0]['ok'],body
        final=context.request.get(BASE+'/api/v1/tasks/'+draft['id']).json();assert final['status']=='todo',final
        assert not errors,errors
        page.screenshot(path=str(ARTIFACTS/'assistant-edit-publish.png'),full_page=True)
        report={'conversation_id':cid,'task_id':draft['id'],'patch_fields':list(patch),'locked_fields':saved['locked_fields'],'status':final['status'],'browser_errors':errors}
        (ARTIFACTS/'assistant-edit-publish.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False,indent=2));browser.close()

if __name__=='__main__':run()
