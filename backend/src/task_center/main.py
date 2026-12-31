import asyncio
from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import uuid
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3]/'.env')

from fastapi import FastAPI,Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse,FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError,OperationalError
from task_center.core.database import init_db,SessionLocal
from task_center.core.errors import AppError
from task_center.i18n import current_locale, message, negotiate
from task_center.api import router
from task_center.extended import router as extended_router,initialize_from_environment,recover_generation_runs,scheduler_tick
from task_center.deployments import router as deployment_router
from task_center.workspace import router as workspace_router
from task_center.imports import router as imports_router
from task_center.github_reference import router as github_reference_router
from task_center.dashboard_analysis import router as dashboard_router
from task_center.file_preview import router as file_preview_router
from task_center.entrypoints.mcp.api import router as mcp_router
from task_center.entrypoints.mcp.platform_review import router as platform_review_router
from task_center.entrypoints.mcp.server import create_mcp_app
from task_center.agent_subscription import router as subscription_router
from task_center.plugin_pairing import router as pairing_router
from task_center.workbench import router as workbench_router
from task_center.devices import router as devices_router
from task_center.office_api import router as office_router
from task_center import recovery, offboarding, feature01, feature02, feature03, feature04, feature05, feature06, feature08
from task_center.agent_oauth import router as oauth_router
from starlette.routing import Route
from task_center.automation import router as automation_router
from task_center.opc.api import router as opc_router

logger=logging.getLogger('task_center')
mcp_app=create_mcp_app()

async def scheduler_loop():
    while True:
        try:await asyncio.to_thread(scheduler_tick)
        except asyncio.CancelledError:raise
        except Exception:logger.exception('background tick failed')
        await asyncio.sleep(15)

@asynccontextmanager
async def lifespan(app):
    if os.getenv('TASK_CENTER_SKIP_MIGRATIONS')=='1':init_db()
    else:
        from task_center.migrate import migrate
        migrate()
    if os.getenv('TASK_CENTER_SEED_DEMO')=='1':
        from task_center.seed import seed_demo
        seed_demo()
    else:
        from task_center.seed import initialize_admin
        initialize_admin()
    initialize_from_environment();recover_generation_runs()
    async with mcp_app.session_manager.run():
        if os.getenv('TASK_CENTER_DISABLE_SCHEDULER') == '1':
            yield
            return
        worker=asyncio.create_task(scheduler_loop())
        try:yield
        finally:
            worker.cancel()
            try:await worker
            except asyncio.CancelledError:pass

app=FastAPI(title='研发任务中心',version='0.1.0',lifespan=lifespan)

@app.middleware('http')
async def request_context(request:Request,call_next):
    request.state.request_id=uuid.uuid4().hex
    language = negotiate(request.headers.get('accept-language', ''))
    token = current_locale.set(language)
    try:
        response = await call_next(request)
    finally:
        current_locale.reset(token)
    if request.url.path.startswith('/api/'):
        response.headers['Content-Language'] = language
    response.headers['X-Request-ID']=request.state.request_id
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers.setdefault('Referrer-Policy','same-origin')
    # 仅已授权的附件预览响应允许本系统同源嵌入，其他页面继续拒绝嵌入。
    response.headers['X-Frame-Options']=response.headers.get('X-Frame-Options','DENY')
    if request.url.path.startswith('/api/'):response.headers['Cache-Control']='no-store'
    return response

@app.exception_handler(AppError)
async def app_error(request,exc):
    return JSONResponse({'code':exc.code,'message':message(exc.message, exc.code),'details':exc.details,'request_id':getattr(request.state,'request_id','')},status_code=exc.status)

@app.exception_handler(RequestValidationError)
async def invalid_request(request,exc):
    return JSONResponse({'code':'VALIDATION_ERROR','message':message('请求参数格式错误'),'details':[{'location':list(e['loc']),'message':e['msg']} for e in exc.errors()],'request_id':getattr(request.state,'request_id','')},status_code=422)

@app.exception_handler(IntegrityError)
async def integrity_error(request,exc):
    return JSONResponse({'code':'CONFLICT','message':message('记录已存在或关联约束冲突'),'request_id':getattr(request.state,'request_id','')},status_code=409)

@app.exception_handler(OperationalError)
async def storage_error(request,exc):
    busy='locked' in str(exc).lower() or 'busy' in str(exc).lower()
    if not busy:logger.error('storage failure request=%s',getattr(request.state,'request_id',''))
    return JSONResponse({'code':'STORAGE_BUSY' if busy else 'STORAGE_ERROR','message':message('存储忙，请稍后重试' if busy else '存储暂不可用'),'request_id':getattr(request.state,'request_id','')},status_code=503)

app.include_router(router);app.include_router(extended_router);app.include_router(mcp_router)
app.include_router(platform_review_router)
app.include_router(subscription_router)
app.include_router(pairing_router)
app.include_router(workbench_router)
app.include_router(feature08.router)
app.include_router(devices_router)
app.include_router(office_router)
for module in (feature01, feature02, feature03, feature04, feature05, feature06):
    app.include_router(module.router)
app.include_router(recovery.router)
app.include_router(offboarding.router)
app.include_router(oauth_router)
app.include_router(automation_router)
app.include_router(opc_router)
app.include_router(github_reference_router)
app.include_router(file_preview_router);app.include_router(dashboard_router);app.include_router(deployment_router);app.include_router(workspace_router);app.include_router(imports_router)
app.router.routes.append(Route('/mcp',mcp_app,methods=['GET','POST','DELETE']))
app.mount('/mcp',mcp_app)

@app.get('/api/v1/demo/availability', include_in_schema=False)
def demo_availability():
    from task_center.seed import reviewer_demo_available
    return JSONResponse({'enabled': reviewer_demo_available()}, headers={'Cache-Control': 'no-store'})

@app.get('/health/live')
def live():return {'status':'UP'}

@app.get('/health/ready')
def ready():
    with SessionLocal() as db:db.execute(text('SELECT 1'))
    return {'status':'UP','database':'sqlite-wal'}

static=Path(__file__).parent/'static'
dev_dist=Path(__file__).resolve().parents[3]/'frontend'/'dist'
web_dir=static if (static/'index.html').exists() else dev_dist
if (web_dir/'assets').is_dir():app.mount('/assets',StaticFiles(directory=web_dir/'assets'),name='assets')

@app.get('/{path:path}',include_in_schema=False)
def spa(path:str):
    if path.startswith(('api/','mcp','health/')):return JSONResponse({'code':'NOT_FOUND','message':message('接口不存在')},status_code=404)
    index=web_dir/'index.html'
    if not index.is_file():return JSONResponse({'message':'前端尚未构建，请执行 pnpm --dir frontend build'},status_code=503)
    return FileResponse(index,headers={'Cache-Control':'no-cache'})
