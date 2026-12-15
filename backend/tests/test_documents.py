from test_api import api_ctx, make_task
from task_center.models import File, Task, TaskFile


def test_document_catalog_permissions_order_and_download(api_ctx):
    c, login, factory, _ = api_ctx
    assert c.get('/api/v1/documents').status_code == 401
    login('admin')
    first, second, secret = [make_task(c)['id'] for _ in range(3)]
    with factory() as db:
        for ident in (first, second, secret):
            db.get(Task, ident).status = 'todo'
        db.get(Task, secret).project_id = 'secret'
        db.commit()

    def upload(name, task_id=None):
        data = {'kind': 'source'}
        if task_id:
            data['task_id'] = task_id
        response = c.post('/api/v1/files', files={'file': (name, b'example content')}, data=data)
        assert response.status_code == 200, response.text
        return response.json()['id']

    shared = upload('shared.txt', first)
    private = upload('private.txt', first)
    upload('mine.txt')
    with factory() as db:
        db.add_all([TaskFile(file_id=shared, task_id=second, shared=True),
                    TaskFile(file_id=shared, task_id=secret, shared=True)])
        db.commit()
    admin = c.get('/api/v1/documents').json()['documents']
    assert len(admin) == 3
    assert len(next(d for d in admin if d['id'] == shared)['tasks']) == 2

    login('alice')
    mine = upload('notes.txt')
    result = c.get('/api/v1/documents').json()
    assert [p['id'] for p in result['projects']] == ['project']
    docs = result['documents']
    assert [d['id'] for d in docs] == [mine, shared]
    assert docs[0]['tasks'] == [] and docs[0]['updated_at'] >= docs[1]['updated_at']
    assert [task['id'] for task in docs[1]['tasks']] == [second]
    assert not {'text', 'storage_key', 'evidence'} & docs[1].keys()
    assert c.get(f'/api/v1/files/{shared}/preview').status_code == 200
    assert c.get(f'/api/v1/files/{shared}/download').content == b'example content'
    assert c.get(f'/api/v1/files/{private}/download').status_code == 404
    with factory() as db:
        db.get(File, mine).ready = False
        db.get(Task, second).fields = {'_discarded_task': True}
        db.commit()
    assert c.get('/api/v1/documents').json()['documents'] == []
