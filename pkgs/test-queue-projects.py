"""Folio uses the dotfiles checkout without inheriting Roblox scheduling."""
import json
from pathlib import Path
import sys
import pytest

from codex_queue import deploy, parallel
from codex_queue.core import Store, Worker, iso
from test_projects import web
from test_workflow import init_repo, Capacity


@pytest.fixture
def folio(tmp_path, monkeypatch):
    root = init_repo(tmp_path / '.dotfiles')
    src = Path(root) / 'pkgs' / 'photo-books'
    src.mkdir(parents=True)
    entry = dict(directory='pkgs/photo-books', name='Folio · Photos',
                 url='https://example.test:10443/#/timeline',
                 health_urls=['http://localhost/photos/healthz'], services=['photo-books.service'])
    reg = tmp_path / 'registry.json'
    reg.write_text(json.dumps(dict(version=1, dotfiles=root, update_command=['true'], apps=[
        dict(name='System', repository=root, branch='main', kind='nixos', projects=[entry])])))
    monkeypatch.setenv('CODEX_QUEUE_DEPLOYMENTS', str(reg))
    store = Store(str(tmp_path/'queue.db'), (str(tmp_path),))
    return store, root, str(src)


def task(path, **kw):
    return dict(repository=path, title='Try', prompt='Check the app', scheduled_at=iso(),
                recurrence='none', **kw)


def test_scoped_project(folio, tmp_path):
    store, root, src = folio
    assert store.projects() == {root: 'System', src: 'Folio · Photos'}
    assert store.managed_repositories() == [root]
    assert store.resolve_project(src) == (root, src)
    store.save_prompt(1, dict(title='Album', repository=src, prompt='Check'))
    assert store.saved_prompts(src)[1]['title'] == 'Album'
    assert not store.saved_prompts(root)
    page = web(store, tmp_path).get('/?project=photo-books&saved=1').text
    assert f'value="{src}" title="{src}" selected>Folio · Photos' in page
    assert 'href="https://example.test:10443/#/timeline"' in page
    with pytest.raises(ValueError):
        store.create_task(task(src, independent=True))
    store.create_task(task(src))
    store.create_task(task(root))
    run = store.claim_due()
    assert not parallel.isolated_game(run)
    assert store.claim_due() is None


    record = dict(run, state='succeeded', start_commit='a', end_commit='b',
                  snapshot=json.dumps({'project': src, 'repository': root}))
    with store.connect() as db:
        deploy.enqueue(db, record, iso())
        plan = json.loads(db.execute('SELECT plan FROM deployments').fetchone()[0])
    assert plan['repository'] == root and plan['name'] == 'Folio · Photos'
    assert 'photo-books.service' in plan['services']
    assert 'http://localhost/photos/healthz' in plan['health_urls']


def test_missing_or_redirected_project(folio, tmp_path):
    store, root, src = folio
    Path(src).rmdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    Path(src).symlink_to(outside)
    assert src not in store.projects()
    with pytest.raises(ValueError):
        store.resolve_project(src)
    with pytest.raises(ValueError):
        store.resolve_project(str(Path(root) / 'pkgs'))


def test_worker_uses_app_source(folio, tmp_path):
    store, root, src = folio
    fake, capture = tmp_path / 'fake', tmp_path / 'argv'
    fake.write_text(f'''#!{sys.executable}
import json, sys
from pathlib import Path
Path({str(capture)!r}).write_text(json.dumps(sys.argv))
sys.stdin.read()
print(json.dumps({{"type":"thread.started", "thread_id":"test-app"}}))
print(json.dumps({{"type":"item.completed","item":{{"type":"agent_message","text":"Done"}}}}))
''')
    fake.chmod(0o700)
    store.create_task(task(src, kind='question'))
    run = store.claim_due()
    Worker(store, str(fake), str(tmp_path), Capacity()).execute(run)
    result = store.get_run(run['id'])
    assert result['state'] == 'succeeded', result.get('error_summary')
    argv = json.loads(capture.read_text())
    assert argv[argv.index('--cd')+1] == src
    assert (result['repository'], result['project']) == (root, src)
