"""D06 browser acceptance against a pinned D01 source export and isolated stack."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tarfile
import time
import urllib.request


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", type=Path, required=True, help="D01 worktree")
    parser.add_argument("--backend-sha", required=True)
    parser.add_argument("--evidence", type=Path, required=True, help="new persistent directory")
    parser.add_argument("--api-port", type=int, default=8126)
    parser.add_argument("--temporal-port", type=int, default=7256)
    parser.add_argument("--web-port", type=int, default=5196)
    parser.add_argument("--browser-test", default="real-api.spec.ts")
    args = parser.parse_args()
    web = Path(__file__).resolve().parents[1]
    backend = args.backend.resolve()
    sha = git(backend, "rev-parse", args.backend_sha)
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    # Refuse occupied ports before spawning any stack component.
    for port in (args.api_port, args.temporal_port, args.web_port):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    source = evidence / "backend-source"
    source.mkdir()
    archive = evidence / "backend.tar"
    with archive.open("wb") as target:
        subprocess.run(["git", "-C", str(backend), "archive", sha, "开发区/paper2agent"], stdout=target, check=True)
    with tarfile.open(archive) as package:
        package.extractall(source, filter="data")
    archive.unlink()
    backend_root = source / "开发区/paper2agent"
    python = backend / "开发区/paper2agent/.venv/bin/python"
    origin = f"http://127.0.0.1:{args.web_port}"
    env = dict(os.environ, P2A_DATABASE=str(evidence / "state.sqlite"),
               P2A_ORIGIN=origin, P2A_SECURE_COOKIE="0",
               P2A_TEMPORAL_ADDRESS=f"127.0.0.1:{args.temporal_port}",
               P2A_TEMPORAL_PORT=str(args.temporal_port),
               P2A_NAMESPACE="p2a-d06-browser", P2A_QUEUE="p2a-d06-browser",
               API_TARGET=f"http://127.0.0.1:{args.api_port}", BASE_URL=origin,
               REAL_API="1", EVIDENCE_DIR=str(evidence), BACKEND_SHA=sha,
               FRONTEND_SHA=git(web, "rev-parse", "HEAD"))
    manifest = {"task_id": "D06", "backend_sha": sha,
                "frontend_sha": env["FRONTEND_SHA"],
                "frontend_dirty": bool(git(web, "status", "--porcelain")),
                "origin": origin, "api": env["API_TARGET"],
                "namespace": env["P2A_NAMESPACE"], "queue": env["P2A_QUEUE"],
                "database": env["P2A_DATABASE"], "commands": [], "result": "starting"}
    processes, logs = [], []

    def launch(name, cmd, cwd):
        log = (evidence / f"{name}.log").open("w")
        logs.append(log)
        manifest["commands"].append({"name": name, "argv": list(map(str, cmd)), "cwd": str(cwd)})
        child = subprocess.Popen(list(map(str, cmd)), cwd=cwd, env=env, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        processes.append(child)
        return child

    def wait_port(port):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if any(p.poll() is not None for p in processes):
                raise RuntimeError("stack exited early; inspect component logs")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.2):
                    return
            except OSError:
                time.sleep(.1)
        raise TimeoutError(f"port {port} did not open")

    try:
        launch("temporal", [python, "-m", "examples.dev_server"], backend_root)
        wait_port(args.temporal_port)
        launch("worker", [python, "-m", "backend.workflow.worker"], backend_root)
        launch("api", [python, "-m", "uvicorn", "backend.api.app:app", "--host", "127.0.0.1", "--port", args.api_port], backend_root)
        wait_port(args.api_port)
        launch("web", ["npm", "run", "dev", "--", "--port", args.web_port, "--strictPort"], web)
        wait_port(args.web_port)
        # Readiness is separate from browser workflow acceptance.
        with urllib.request.urlopen(env["API_TARGET"] + "/health") as response:
            manifest["health"] = json.load(response)
        command = ["npx", "playwright", "test", args.browser_test]
        manifest["commands"].append({"name": "browser", "argv": command, "cwd": str(web)})
        with (evidence / "browser.log").open("w") as log:
            result = subprocess.run(command, cwd=web, env=env, stdout=log, stderr=subprocess.STDOUT)
        manifest["result"] = "passed" if result.returncode == 0 else "failed"
        return result.returncode
    except Exception as error:
        manifest["result"] = "error"
        manifest["error"] = str(error)
        raise
    finally:
        for child in reversed(processes):
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
        for child in processes:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        for log in logs:
            log.close()
        (evidence / "run.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
