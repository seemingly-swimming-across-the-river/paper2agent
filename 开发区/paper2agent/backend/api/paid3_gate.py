"""Local, single-consumption gate for a fixed synthetic paid experiment."""
import hashlib
import ipaddress
import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit


def config(settings, request=None):
    path = os.getenv("P2A_PAID3_AUTH_FILE")
    ledger = os.getenv("P2A_PAID3_LEDGER")
    if not path or not ledger or not os.getenv("P2A_PAID3_KEY_FILE"):
        return None
    try:
        if request is not None:
            if not request.client or not ipaddress.ip_address(request.client.host).is_loopback:
                return None
            if urlsplit(settings.origin).hostname not in ("localhost", "127.0.0.1", "::1"):
                return None
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid() or info.st_size > 4096:
                return None
            raw = os.read(fd, 4097)
        finally:
            os.close(fd)
        value = json.loads(raw)
        if set(value) != {"account_id", "run_id", "database", "ledger", "temporal_address", "namespace", "queue"}:
            return None
        if any(not isinstance(value[k], str) or not re.fullmatch(r"[0-9a-f]{32}", value[k]) for k in ("account_id", "run_id")):
            return None
        from backend.paid3.provider import AUTHORIZED_LEDGER_DIR
        if ledger != str(AUTHORIZED_LEDGER_DIR):
            return None
        ledger_path = Path(ledger)
        if not ledger_path.is_absolute() or ledger_path.is_symlink() or not ledger_path.is_dir() or str(ledger_path.resolve()) != ledger:
            return None
        if value["ledger"] != ledger or value["database"] != str(Path(settings.database).resolve()):
            return None
        if (value["temporal_address"], value["namespace"], value["queue"]) != (settings.temporal_address, settings.namespace, settings.queue):
            return None
        value["digest"] = hashlib.sha256(raw).hexdigest()
        return value
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def claim(value):
    """Persist a single claim per budget ledger before creating an outbox."""
    directory = Path(value["ledger"])
    path = directory / ".api-single-run-claim.json"
    encoded = json.dumps({k: value[k] for k in ("account_id", "run_id", "database", "digest")}, sort_keys=True).encode()
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return False
    try:
        os.write(fd, encoded)
        os.fsync(fd)
    finally:
        os.close(fd)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return True


def claimed(value):
    path = Path(value["ledger"]) / ".api-single-run-claim.json"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid() or info.st_size > 4096:
                return False
            data = json.loads(os.read(fd, 4097))
        finally:
            os.close(fd)
        return data == {k: value[k] for k in ("account_id", "run_id", "database", "digest")}
    except (OSError, ValueError, TypeError):
        return False


def used(value):
    path = Path(value["ledger"]) / ".api-single-run-claim.json"
    return path.exists() or path.is_symlink()
