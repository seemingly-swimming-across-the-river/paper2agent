"""Restricted runner for the D10 synthetic CPU exercise, not a production sandbox.

The caller supplies source text, not a path or command.  Bubblewrap isolation is
mandatory: a failure to create it is reported and never falls back to the host.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import time

_MAX_SOURCE = 64 * 1024
_MAX_OUTPUT = 1024 * 1024


def run_fixture(source: str, job_dir: Path, *, timeout_seconds: float = 5.0) -> dict:
    """Run one synthetic Python fixture in a new, private job directory.

    ``job_dir`` must not exist; callers own the parent and choose a fresh job ID.
    Only stdout/stderr and a source snapshot are persisted. /output and /tmp are
    bounded, ephemeral tmpfs mounts; neither is a general artifact collector.
    """
    if not isinstance(source, str):
        raise TypeError('source must be text')
    encoded = source.encode('utf-8')
    if len(encoded) > _MAX_SOURCE:
        raise ValueError('source exceeds 64 KiB')
    if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 30:
        raise ValueError('timeout must be between 0 and 30 seconds')
    job_dir = Path(job_dir)
    job_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
    snapshot = job_dir / 'source.py'
    snapshot.write_bytes(encoded)
    snapshot.chmod(0o400)
    out_path, err_path, info_path = (job_dir / name for name in ('stdout.log', 'stderr.log', 'sandbox-info.json'))
    command = [
        '/usr/bin/prlimit', '--as=536870912', '--fsize=1048576',
        '--nofile=64', f'--cpu={max(1, int(timeout_seconds) + 1)}', '--',
        '/usr/bin/bwrap', '--unshare-all', '--die-with-parent', '--new-session',
        '--cap-drop', 'ALL', '--clearenv', '--setenv', 'PATH', '/usr/bin:/bin',
        '--setenv', 'HOME', '/tmp', '--ro-bind', '/usr', '/usr',
        '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
        '--proc', '/proc', '--dev', '/dev', '--size', '8388608', '--tmpfs', '/tmp',
        '--size', '8388608', '--tmpfs', '/output', '--dir', '/input',
        '--ro-bind', str(snapshot.resolve()), '/input/task.py', '--chdir', '/output',
    ]
    started = time.monotonic()
    timed_out = False
    exit_code = None
    launch_error = ''
    with out_path.open('wb') as stdout, err_path.open('wb') as stderr, info_path.open('wb') as info:
        try:
            proc = subprocess.Popen(
                [*command, '--info-fd', str(info.fileno()), '--', '/usr/bin/python3', '-I', '-B', '/input/task.py'],
                stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                pass_fds=(info.fileno(),), start_new_session=True, close_fds=True,
                env={'PATH': '/usr/bin:/bin'},
            )
            try:
                exit_code = proc.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                exit_code = proc.wait()
        except OSError as exc:
            launch_error = f'{type(exc).__name__}: {exc}'
    elapsed = time.monotonic() - started
    info_bytes = info_path.read_bytes()
    try:
        info_record = json.loads(info_bytes)
        sandbox_started = isinstance(info_record, dict) and isinstance(info_record.get('child-pid'), int)
    except (ValueError, UnicodeDecodeError):
        sandbox_started = False
    if not sandbox_started:
        status = 'sandbox_unavailable'
    elif timed_out:
        status = 'timed_out'
    else:
        status = 'succeeded' if exit_code == 0 else 'failed'
    stdout_text = out_path.read_bytes()[:_MAX_OUTPUT].decode('utf-8', errors='replace')
    stderr_text = err_path.read_bytes()[:_MAX_OUTPUT].decode('utf-8', errors='replace')
    if launch_error:
        stderr_text = (stderr_text + '\n' + launch_error).strip()
    result = {
        'status': status, 'exit_code': exit_code, 'stdout': stdout_text,
        'stderr': stderr_text, 'elapsed_seconds': elapsed,
        'source_sha256': hashlib.sha256(encoded).hexdigest(),
        'stdout_sha256': hashlib.sha256(out_path.read_bytes()).hexdigest(),
        'stderr_sha256': hashlib.sha256(err_path.read_bytes()).hexdigest(),
        'sandbox_started': sandbox_started,
    }
    (job_dir / 'feedback.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result
