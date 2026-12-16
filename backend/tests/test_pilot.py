import runpy
from pathlib import Path


def test_pilot_fresh_isolated_trial(tmp_path, monkeypatch):
    pilot = runpy.run_path(str(Path(__file__).resolve().parents[2]/'scripts/pilot.py'))
    main = pilot['main']
    monkeypatch.setitem(main.__globals__, 'ROOT', tmp_path)
    monkeypatch.setitem(main.__globals__, 'diagnostics', lambda: {'web_build': True, 'packages': {'python-dotenv':'1.2.0'}})
    monkeypatch.setenv('TASK_CENTER_DATABASE_URL', 'real-connection')
    monkeypatch.setenv('DEVFLOW_BOT_FEISHU', 'real-channel')
    monkeypatch.setattr('sys.argv', ['pilot.py'])
    calls = []
    def capture(cmd, cwd, env):
        assert cwd == tmp_path and '127.0.0.1' in cmd
        assert cmd[cmd.index('--port')+1] == '0'
        assert env['PYTHON_DOTENV_DISABLED'] == env['TASK_CENTER_DISABLE_SCHEDULER'] == '1'
        assert 'TASK_CENTER_DATABASE_URL' not in env and 'DEVFLOW_BOT_FEISHU' not in env
        calls.append(Path(env['TASK_CENTER_DATA_DIR']))
        return 0
    monkeypatch.setattr('subprocess.call', capture)
    assert main() == main() == 0
    assert calls[0] != calls[1] and not any(p.exists() for p in calls)
    assert 'real-' not in str(pilot['diagnostics']())


def test_pilot_interrupt_only_cleans_current_trial(tmp_path, monkeypatch):
    pilot = runpy.run_path(str(Path(__file__).resolve().parents[2]/'scripts/pilot.py'))
    main = pilot['main']
    monkeypatch.setitem(main.__globals__, 'ROOT', tmp_path)
    monkeypatch.setitem(main.__globals__, 'diagnostics', lambda: {'web_build': True, 'packages': {'python-dotenv':'1.2.0'}})
    monkeypatch.setattr('sys.argv', ['pilot.py'])
    sibling = tmp_path/'.agent-tmp/pilot/trial-existing'
    sibling.mkdir(parents=True)
    def interrupt(cmd, cwd, env):
        folder = Path(env['TASK_CENTER_DATA_DIR'])
        assert folder != sibling and folder.is_dir()
        (folder/'example.txt').write_text('demo')
        raise KeyboardInterrupt()
    monkeypatch.setattr('subprocess.call', interrupt)
    assert main() == 130
    assert list(sibling.parent.iterdir()) == [sibling]
