"""显式核对平台插件清单和前端使用的实际业务接口。"""
import ast
import inspect
import textwrap
from pathlib import Path
from typing import get_args

from fastapi.routing import APIRoute, iter_route_contexts

from task_center import feature03, feature05, feature06, main
from task_center.core.security import get_principal
from task_center.deployments import TEXT_FIELDS
from task_center.entrypoints.mcp.platform_catalog import ACTIONS, BY_NAME, WEB_ONLY_ROUTES
from task_center.entrypoints.mcp.platform_fields import describe, validate
from task_center.entrypoints.mcp.platform_io import SECRET_FIELDS
from task_center.services import TaskService


def authenticated(dep):
    return dep.call is get_principal or any(authenticated(child) for child in dep.dependencies)


def test_catalog_follows_every_authenticated_business_route():
    routes = {(verb, route.path) for route in iter_route_contexts(main.app.routes)
              if isinstance(route.original_route, APIRoute) and authenticated(route.dependant)
              for verb in route.methods}
    offered = {(a.method, a.path) for a in ACTIONS}
    assert offered.isdisjoint(WEB_ONLY_ROUTES)
    assert all(reason.strip() for reason in WEB_ONLY_ROUTES.values())
    assert len(ACTIONS) == len(BY_NAME)
    assert routes == offered | WEB_ONLY_ROUTES.keys()
    assert len(ACTIONS) == len({(a.method,a.path,a.selector) for a in ACTIONS})


def test_dependency_replacement_requires_human_judgement():
    assert ('POST', '/api/v1/tasks/{ident}/replace-dependency') in WEB_ONLY_ROUTES
    assert not any(a.route == '/tasks/{ident}/{action}' and
                   a.selector in {'replace-dependency', 'replace_dependency'} for a in ACTIONS)


def test_handover_confirmation_is_web_only():
    assert ('POST','/api/v1/tasks/{ident}/retain_delivery') in WEB_ONLY_ROUTES
    assert not any(a.selector=='retain_delivery' for a in ACTIONS)


def test_dynamic_buttons_are_individually_registered():
    def choices(path):
        return {a.selector for a in ACTIONS if a.route==path and a.method=='POST'}
    assert choices('/feature-06/{name}') == set(feature06.OPERATIONS)
    assert choices('/execution/{task_id}') == set(get_args(feature05.Command.model_fields['action'].annotation))
    assert {a.fixed for a in ACTIONS if a.route=='/feature-03/notifications' and a.method=='POST'} == set(
        get_args(feature03.Message.model_fields['action'].annotation))
    assert choices('/devices/{device_id}/{action}') == {'pause','resume','automatic','directed','disconnect'}
    tree = ast.parse(textwrap.dedent(inspect.getsource(TaskService.action)))
    selectors = set()
    for comp in ast.walk(tree):
        if isinstance(comp,ast.Compare) and isinstance(comp.left,ast.Name) and comp.left.id=='action':
            for item in comp.comparators:
                selectors.update(n.value for n in ast.walk(item) if isinstance(n,ast.Constant) and isinstance(n.value,str))
    # edit 仅存在于前端按钮列表，服务层明确要求走 PATCH。
    assert (BY_NAME['tasks.update'].method, BY_NAME['tasks.update'].route)==('PATCH','/tasks/{ident}')
    assert choices('/tasks/{ident}/{action}') == selectors - {'edit'}


def test_forms_expose_the_fields_and_preserve_required_parameters():
    for a in ACTIONS:
        spec=describe(a)
        props=spec['body'].get('properties',{})
        assert not SECRET_FIELDS.intersection(props), a.name
        assert set(spec['body'].get('required',[])) <= set(props), a.name
        if a.fixed:
            assert 'action' not in props
        if a.selector and not a.fixed:
            assert not set(a.ids).intersection(a.fixed_ids)
    def fields(name):
        return set(describe(BY_NAME[name])['body']['properties'])
    assert TEXT_FIELDS <= fields('deployments.update')
    assert {'provider','model'}<=fields('models.test')
    assert {'expected_version','assignee_id','due_date'}<=fields('tasks.dispatch_test')
    assert {'start','end','date_field'}<=set(describe(BY_NAME['tasks.list'])['query'])
    assert 'title' in fields('tasks.create')
    assert {'id'}==fields('inbox.read')
    assert 'expected_version' in fields('tasks.accept')
    for name in ('account.password','account.email_confirm','users.update','mail.create','deployments.create'):
        assert describe(BY_NAME[name])['private_fields']
    for name in ('tasks.list','projects.list','users.list','leave.list','customers.list'):
        validate(BY_NAME[name],{})


def test_catalog_covers_the_actual_frontend_pages_and_all_actions():
    from task_center.entrypoints.mcp.platform_catalog import PAGES
    # 两个动态详情页分别从任务和本人确认链接进入，没有单独的侧栏入口。
    main_ts = (Path(__file__).resolve().parents[2] / 'frontend/src/main.ts').read_text()
    paths = ast.literal_eval(main_ts.split('const routes=', 1)[1].split('.map(', 1)[0])
    assert set(PAGES) == {path for path in paths if ':' not in path}
    modules = {action.name.split('.')[0] for action in ACTIONS}
    assert {module for _, groups in PAGES.values() for module in groups} == modules


def test_plugin_form_types_follow_task_and_deployment_options():
    from task_center.deployments import ENVIRONMENTS, STATUSES
    from task_center.task_types import TASK_TYPES
    task = describe(BY_NAME['tasks.create'])['body']
    assert set(task['required']) == {'project_id', 'owner_team_id', 'title'}
    assert set(task['properties']['type']['enum']) == set(TASK_TYPES)
    assert 'summary' in describe(BY_NAME['tasks.submit'])['body']['required']
    assert describe(BY_NAME['tasks.accept'])['body']['properties']['delivery_version']['type'] == 'integer'
    assert set(describe(BY_NAME['leave.create'])['body']['required']) == {'start_date', 'end_date'}
    deployment = describe(BY_NAME['deployments.update'])['body']['properties']
    assert set(deployment['environment']['enum']) == ENVIRONMENTS
    assert set(deployment['status']['enum']) == STATUSES
