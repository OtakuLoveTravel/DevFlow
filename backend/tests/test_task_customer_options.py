from test_extended import ext_ctx,ext_draft
from task_center.models import Customer,Task,ProjectCustomer
from task_center.services import TaskService
from task_center.core.security import principal_for_user
from sqlalchemy import select,func


def test_task_customer_can_be_selected_without_prior_project_link(ext_ctx):
    db,admin,*_=ext_ctx;db.add(Customer(id='unlinked-customer',name='未预关联客户'));db.commit()
    svc=TaskService(db,principal_for_user(admin))
    draft=svc.create_task({'title':'独立选择客户','project_id':'project','owner_team_id':'team','customer_id':'unlinked-customer'})
    assert draft['customer_id']=='unlinked-customer'
    assert db.scalar(select(func.count()).select_from(ProjectCustomer).where(ProjectCustomer.customer_id=='unlinked-customer'))==0
    other=ext_draft(db,admin);changed=svc.update_task(other['id'],{'expected_version':other['version'],'customer_id':'unlinked-customer'})
    assert changed['customer_id']=='unlinked-customer'


def test_unknown_customer_still_rejected_without_creating_record(ext_ctx):
    import pytest
    from task_center.core.errors import AppError
    db,admin,*_=ext_ctx;svc=TaskService(db,principal_for_user(admin))
    with pytest.raises(AppError) as error:svc.create_task({'title':'不存在客户','project_id':'project','owner_team_id':'team','customer_id':'missing'})
    assert error.value.code=='VALIDATION_ERROR'
    assert db.scalar(select(func.count()).select_from(Customer))==0
