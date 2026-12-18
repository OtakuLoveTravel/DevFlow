"""Isolated user homes, no live enrollment, no contact with the DevFlow platform."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

import pytest

from task_center.agent_plugins import plugin_bytes


NODE = shutil.which('node')
BASE = 'https://tasks.example.org'
pytestmark = pytest.mark.skipif(not NODE, reason='Node.js required')


@pytest.fixture
def client_home(tmp_path,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE',str(tmp_path/'plugins.ed25519'))
    home = tmp_path/'User with spaces'
    home.mkdir()
    (home/".codex").mkdir()
    return home


def prepare(home, client):
    source = home/'download'
    name = client+'.zip'
    with zipfile.ZipFile(io.BytesIO(plugin_bytes(name, BASE))) as archive:
        archive.extractall(source)
    package = source/'plugins/devflow'
    (package/'pairing.cjs').write_text("""
module.exports.enroll = async () => {
  await new Promise(resolve => setTimeout(resolve, 5))
  require('fs').appendFileSync(require('path').join(require('os').homedir(), 'paired'), __dirname+'\\n')
}
""")
    (package/'unexpected.cjs').write_text("throw Error('unexpected')")
    resign(home, '2.0.0')
    return home/'.devflow/marketplaces'/client


def resign(home, version):
    import base64
    import hashlib
    from task_center.plugin_signing import signature
    root = home/'download'
    path = root/'devflow-signature.json'
    metadata = json.loads(base64.b64decode(json.loads(path.read_bytes())['payload']))
    metadata['version'] = version
    for name in metadata['files']:
        metadata['files'][name] = hashlib.sha256((root/name).read_bytes()).hexdigest()
    path.write_text(json.dumps(signature(metadata)))


def run(home, ok=True, rollback=False):
    env = {**os.environ, 'HOME':str(home), 'USERPROFILE':str(home), 'CODEX_HOME':str(home/'.codex'),
           'PATH':str(home/'bin') + os.pathsep + os.environ['PATH']}
    result = subprocess.run([NODE, str(home/'download/install.cjs')] + (['--rollback'] if rollback else []), cwd=home, env=env, timeout=30,
                            encoding='utf-8', capture_output=True)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    return result


@pytest.mark.skipif(not shutil.which('codex'), reason='Codex CLI unavailable')
def test_codex_real_registration_and_upgrade(client_home):
    home = client_home
    target = prepare(home, 'codex')
    run(home)
    assert str(target) in (home/'.codex/config.toml').read_text().replace('\\\\', '\\')
    assert (home/'paired').read_text().splitlines() == [str(target/'plugins/devflow')]
    assert not (target/'plugins/devflow/unexpected.cjs').exists()
    for name in ('approval.cjs', 'NativeApproval.swift'):
        assert (target/'plugins/devflow'/name).read_bytes() == (home/'download/plugins/devflow'/name).read_bytes()
    run(home)
    instructions = Path('plugins/devflow/instructions.md')
    original = (target/instructions).read_bytes()
    (home/'download'/instructions).write_text('Updated instructions')
    manifest = home/'download/plugins/devflow/.codex-plugin/plugin.json'
    metadata = json.loads(manifest.read_bytes())
    metadata['version'] = '2.0.1'
    manifest.write_text(json.dumps(metadata))
    resign(home,'2.0.1')
    run(home)
    assert (target/instructions).read_text() == 'Updated instructions'
    assert any(p.read_text() == 'Updated instructions'
               for p in (home/'.codex/plugins/cache').rglob('instructions.md'))
    run(home,rollback=True)
    assert (target/instructions).read_bytes() == original
    assert json.loads((target/'.devflow-managed.json').read_bytes())['history'][-1]['action'] == 'rollback'
    (target/instructions).write_text('local edits')
    run(home, ok=False)
    assert (target/instructions).read_text() == 'local edits'


@pytest.mark.skipif(os.name == 'nt', reason='POSIX simulated host')
def test_codebuddy_cli_registration_and_update(client_home):
    home = client_home
    target = prepare(home, 'codebuddy')
    (home/'bin').mkdir()
    script = home/'bin/codebuddy'
    script.write_text("""#!/bin/sh
echo "$@" >> "$HOME/commands"
case "$2 $3" in
  'marketplace list') if [ -e "$HOME/market" ]; then cat "$HOME/market"; fi ;;
  'marketplace add') echo "devflow-local $4" > "$HOME/market" ;;
esac
""")
    script.chmod(0o700)
    run(home)
    run(home)
    commands = (home/'commands').read_text().splitlines()
    assert commands.count(f'plugin marketplace add {target}') == 1
    assert 'plugin install devflow@devflow-local' in commands
    assert 'plugin update devflow@devflow-local' in commands
    (home/'market').write_text('devflow-local /unmanaged/location')
    run(home, ok=False)


@pytest.mark.parametrize('client,directory', [('codebuddy-ide','.codebuddy'),('cursor','.cursor')])
def test_ide_backup_merge_and_reinstall(client_home, client, directory):
    home = client_home
    target = prepare(home, client)
    config = home/directory/'mcp.json'
    config.parent.mkdir()
    original = '{"mcpServers":{"custom":{"command":"keep"}},"extra":true}'
    config.write_text(original)
    run(home)
    run(home)
    assert [p.read_text() for p in config.parent.glob('mcp.json.backup-*')] == [original]
    data = json.loads(config.read_bytes())
    assert data['mcpServers']['custom']['command'] == 'keep' and data['extra']
    assert data['mcpServers']['devflow']['args'] == [str(target/'plugins/devflow/bridge.cjs')]
    data['mcpServers']['devflow']['command'] = 'mine'
    config.write_text(json.dumps(data))
    run(home, ok=False)
    assert json.loads(config.read_bytes()) == data


@pytest.mark.parametrize('original', ['{"mcpServers":{"devflow":{}}}', 'invalid', '{"mcpServers":null}', '[]'])
def test_ide_conflicts_do_not_modify_existing_config(client_home, original):
    home = client_home
    target = prepare(home, 'codebuddy-ide')
    config = home/'.codebuddy/mcp.json'
    config.parent.mkdir()
    config.write_text(original)
    run(home, ok=False)
    assert config.read_text() == original and not target.exists() and not (home/'paired').exists()


def test_protect_market_origin_and_existing_directories(client_home):
    home = client_home
    target = prepare(home, 'codebuddy-ide')
    run(home)
    location = Path('plugins/devflow/platform.json')
    (home/'download'/location).write_text(json.dumps({'client':'codebuddy-ide','base_url':'https://other.example'}))
    run(home, ok=False)
    assert json.loads((target/location).read_bytes())['base_url'] == BASE
    (target/'.devflow-managed.json').unlink()
    run(home, ok=False)
    assert not (target/'.devflow-managed.json').exists()


@pytest.mark.skipif(os.name == 'nt', reason='Windows symlink privileges vary')
def test_reject_linked_configuration_and_linked_package(client_home):
    home = client_home
    target = prepare(home, 'codebuddy-ide')
    config = home/'.codebuddy/mcp.json'
    config.parent.mkdir()
    other = home/'other.json'
    other.write_text('{}')
    config.symlink_to(other)
    run(home, ok=False)
    assert config.is_symlink() and other.read_text() == '{}'
    config.unlink()
    module = home/'download/plugins/devflow/pairing.cjs'
    module.unlink()
    module.symlink_to(other)
    run(home, ok=False)
    assert not target.exists() and not config.exists()


def test_enrollment_can_retry_after_failure(client_home):
    home = client_home
    target = prepare(home, 'codebuddy-ide')
    module = home/'download/plugins/devflow/pairing.cjs'
    original = module.read_bytes()
    module.write_text("exports.enroll = async () => {throw Error('sensitive error')}")
    resign(home,'2.0.0')
    failed = run(home, ok=False)
    assert 'sensitive error' not in failed.stderr
    assert (target/'plugins/devflow/bridge.cjs').is_file()
    module.write_bytes(original)
    resign(home,'2.0.1')
    run(home)
    assert (home/'paired').is_file()


def test_signed_upgrade_and_explicit_rollback(client_home):
    home = client_home
    target = prepare(home, 'codebuddy-ide')
    run(home)
    original = (target/'plugins/devflow/instructions.md').read_bytes()
    changed = home/'download/plugins/devflow/instructions.md'
    changed.write_text('Reviewed release')
    run(home,ok=False)  # edited file
    resign(home,'1.9.0')
    run(home,ok=False)  # signed downgrade
    resign(home,'2.0.0')
    run(home,ok=False)  # republished version
    resign(home,'2.0.1')
    run(home)
    assert (target/'plugins/devflow/instructions.md').read_text() == 'Reviewed release'
    run(home,rollback=True)
    assert (target/'plugins/devflow/instructions.md').read_bytes() == original
    state = json.loads((target/'.devflow-managed.json').read_bytes())
    assert state['version'] == '2.0.0' and state['history'][-1]['action']=='rollback'


def test_changed_signing_key_is_rejected(client_home,monkeypatch):
    home = client_home
    target = prepare(home,'codebuddy-ide')
    run(home)
    marker = target/'.devflow-managed.json'
    before = marker.read_bytes()
    monkeypatch.setenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE',str(home/'another-key'))
    resign(home,'2.0.1')
    run(home,ok=False)
    assert marker.read_bytes() == before


@pytest.mark.skipif(os.name == 'nt', reason='POSIX simulated host')
def test_host_failure_restores_previous_market(client_home):
    home = client_home
    target = prepare(home,'codebuddy')
    (home/'bin').mkdir()
    script = home/'bin/codebuddy'
    script.write_text("""#!/bin/sh
case "$2 $3" in
  'marketplace list') if [ -e "$HOME/market" ]; then cat "$HOME/market"; fi ;;
  'marketplace add') echo "devflow-local $4" > "$HOME/market" ;;
  'update devflow@devflow-local')
    if grep -q 'broken update' "$HOME/.devflow/marketplaces/codebuddy/plugins/devflow/instructions.md"; then exit 1; fi ;;
esac
""")
    script.chmod(0o700)
    run(home)
    marker = target/'.devflow-managed.json'
    old = marker.read_bytes()
    (home/'download/plugins/devflow/instructions.md').write_text('broken update')
    resign(home,'2.0.1')
    run(home,ok=False)
    assert marker.read_bytes()==old


def test_standalone_installer_script_and_pin(client_home,monkeypatch):
    from task_center import agent_plugins
    home = client_home
    original = agent_plugins._source
    monkeypatch.setattr(agent_plugins,'_source',lambda name:
        "exports.enroll = async () => {}" if name=='pairing.cjs' else original(name))
    script = agent_plugins.installer_bytes('codebuddy-ide',BASE)
    env = {**os.environ,'HOME':str(home),'USERPROFILE':str(home)}
    def install(data,**options):
        return subprocess.run([NODE,'-'],input=data,cwd=home,env={**env,**options},
                              capture_output=True,timeout=10)
    assert install(script,DEVFLOW_SIGNING_FINGERPRINT='invalid').returncode
    assert install(script.replace(b'async () => {}',b'async () => {throw Error()}')).returncode
    assert not (home/'.devflow').exists()
    assert not install(script).returncode
    assert (home/'.codebuddy/mcp.json').is_file()


def test_upgrade_from_signed_pre_upload_version(client_home):
    import base64
    from task_center.plugin_signing import signature
    home = client_home
    target = prepare(home, 'codebuddy-ide')
    run(home)
    marker = target/'.devflow-managed.json'
    module = 'plugins/devflow/upload.cjs'
    installed = json.loads(marker.read_bytes())
    proof = json.loads(base64.b64decode(installed['proof']['payload']))
    (target/module).unlink()
    del installed['hashes'][module]
    marker.write_text(json.dumps(installed))
    resign(home,'2.0.1')
    run(home,ok=False)  # Cannot simply remove a signed module.
    del proof['files'][module]
    installed['proof'] = signature(proof)
    marker.write_text(json.dumps(installed))
    run(home)
    assert (target/module).is_file()
    run(home,rollback=True)
    assert not (target/module).exists()
    run(home)
    assert (target/module).is_file()


@pytest.mark.parametrize('client,directory', [('codebuddy-ide','.codebuddy'),('cursor','.cursor')])
def test_unregister_only_managed_server(client_home, client, directory):
    home = client_home
    prepare(home, client)
    run(home)
    config = home/directory/'mcp.json'
    data = json.loads(config.read_bytes())
    data['mcpServers']['custom'] = {'command':'keep'}
    config.write_text(json.dumps(data))
    env = {'HOME':str(home), 'USERPROFILE':str(home), 'PATH':os.environ['PATH']}
    cmd = [NODE, str(home/'download/install.cjs'), '--unregister']
    for _ in range(2):
        subprocess.run(cmd, cwd=home, env=env, timeout=10, check=True)
        assert json.loads(config.read_bytes())['mcpServers'] == {'custom':{'command':'keep'}}
    assert len((home/'paired').read_text().splitlines()) == 1
    data['mcpServers']['devflow']['command'] = 'changed'
    config.write_text(json.dumps(data))
    assert subprocess.run(cmd, cwd=home, env=env, timeout=10).returncode
    assert json.loads(config.read_bytes()) == data


@pytest.mark.skipif(os.name=='nt', reason='POSIX simulated CLI')
@pytest.mark.parametrize('other', [False,True])
def test_codex_unrelated_missing_market_does_not_hide_source_conflict(client_home,other):
    home = client_home
    target = prepare(home,'codex')
    binary = home/'bin/codex'
    binary.parent.mkdir()
    binary.write_text("""#!/bin/sh
case "$*" in
 'plugin marketplace list --json') echo 'Error: failed to load marketplace(s): unrelated missing manifest' >&2; exit 1 ;;
 'plugin list --marketplace devflow-local --available --json') cat "$HOME/scoped" ;;
 'plugin marketplace add '*) touch "$HOME/registered" ;;
 'plugin add devflow@devflow-local') touch "$HOME/installed" ;;
 *) exit 1 ;;
esac
""")
    binary.chmod(0o700)
    def results(entries):
        (home/'scoped').write_text(json.dumps(dict(installed=entries,available=[])))
    results([])
    run(home)
    assert (home/'registered').exists()
    (home/'registered').unlink()
    (home/'installed').unlink()
    results([dict(marketplaceName='devflow-local',
                  marketplaceSource=dict(sourceType='local',source=str(home/'other' if other else target)))])
    run(home,ok=not other)
    assert (home/'installed').exists() == (not other)
    assert not (home/'registered').exists()
