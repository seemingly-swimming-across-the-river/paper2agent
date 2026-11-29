import hashlib
import json
import os
from pathlib import Path
import pytest

from backend.runner.d10_sandbox import run_fixture


def test_refuses_invalid_input_and_reuse(tmp_path):
    with pytest.raises(TypeError):
        run_fixture(Path('/etc/passwd'), tmp_path / 'a')
    with pytest.raises(ValueError):
        run_fixture('x' * (64 * 1024 + 1), tmp_path / 'b')
    with pytest.raises(ValueError):
        run_fixture('', tmp_path / 'c', timeout_seconds=31)
    existing = tmp_path / 'existing'
    existing.mkdir()
    with pytest.raises(FileExistsError):
        run_fixture('', existing)


def test_fail_closed_when_sandbox_does_not_start(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError('denied')
    monkeypatch.setattr('backend.runner.d10_sandbox.subprocess.Popen', denied)
    result = run_fixture("print('should not run')", tmp_path / 'closed')
    assert result['status'] == 'sandbox_unavailable'
    assert result['exit_code'] is None and result['stdout'] == ''
    assert 'PermissionError' in result['stderr']
    assert json.loads((tmp_path / 'closed' / 'feedback.json').read_text())['status'] == 'sandbox_unavailable'


def require_sandbox(result):
    if result['status'] == 'sandbox_unavailable':
        pytest.skip('bubblewrap unavailable in this execution environment: ' + result['stderr'][:200])


def test_actual_failure_then_repair_and_host_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("D10_SECRET", "should-never-cross")
    failed = run_fixture("print(missing_name)\n", tmp_path / 'first')
    require_sandbox(failed)
    assert failed['status'] == 'failed' and failed['exit_code'] != 0
    assert 'NameError' in failed['stderr']
    source = "print('answer=42')\n"
    fixed = run_fixture(source, tmp_path / 'second')
    assert fixed['status'] == 'succeeded' and fixed['stdout'].strip() == 'answer=42'
    assert fixed['source_sha256'] == hashlib.sha256(source.encode()).hexdigest()
    probe = run_fixture("import os, socket\nassert not os.path.exists('/etc/passwd')\nassert not os.path.exists('/home')\nassert not os.environ.get('D10_SECRET')\ntry:\n open('/input/task.py', 'w')\n raise AssertionError('input unexpectedly writable')\nexcept OSError:\n pass\ns=socket.socket()\ntry:\n s.connect(('1.1.1.1', 80))\n raise AssertionError('network unexpectedly reachable')\nexcept OSError:\n print('isolated')\n", tmp_path / 'probe')
    assert probe['status'] == 'succeeded', probe
    assert probe['stdout'].strip() == 'isolated'


def test_actual_timeout(tmp_path):
    result = run_fixture('while True: pass\n', tmp_path / 'timeout', timeout_seconds=0.3)
    require_sandbox(result)
    assert result['status'] == 'timed_out'
