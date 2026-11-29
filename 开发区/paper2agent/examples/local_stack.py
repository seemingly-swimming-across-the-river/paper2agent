"""Run a persistent, isolated demo stack; no credentials or provider calls."""

import argparse
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import httpx


class LocalStack:
    def __init__(
        self,
        root: Path,
        api_port: int,
        temporal_port: int,
        namespace: str,
        queue: str,
        origin: str,
    ):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.url = f"http://127.0.0.1:{api_port}"
        self.api_port = api_port
        self.temporal_port = temporal_port
        self.env = dict(
            os.environ,
            P2A_DATABASE=str(self.root / "state.sqlite"),
            P2A_ORIGIN=origin,
            P2A_SECURE_COOKIE="0",
            P2A_TEMPORAL_ADDRESS=f"127.0.0.1:{temporal_port}",
            P2A_TEMPORAL_PORT=str(temporal_port),
            P2A_NAMESPACE=namespace,
            P2A_QUEUE=queue,
        )
        self.processes = {}
        self.logs = []

    def spawn(self, name, args):
        log = (self.root / f"{name}.log").open("a")
        self.logs.append(log)
        self.processes[name] = subprocess.Popen(
            [sys.executable, *args],
            env=self.env,
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=Path(__file__).resolve().parents[1],
        )

    def start(self, worker=True):
        # Fail before launch if a requested port belongs to another environment.
        for port in (self.api_port, self.temporal_port):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", port))
        self.spawn("temporal", ["-m", "examples.dev_server"])
        for _ in range(300):
            if self.processes["temporal"].poll() is not None:
                raise RuntimeError("Temporal exited; inspect temporal.log")
            try:
                with socket.create_connection(
                    ("127.0.0.1", self.temporal_port), timeout=0.2
                ):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("Temporal did not listen")
        if worker:
            self.start_worker()
        self.spawn(
            "api",
            [
                "-m",
                "uvicorn",
                "backend.api.app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.api_port),
            ],
        )
        for _ in range(100):
            if self.processes["api"].poll() is not None:
                raise RuntimeError("API exited; inspect api.log")
            try:
                if httpx.get(self.url + "/health", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise TimeoutError("API not ready")

    def start_worker(self):
        if "worker" in self.processes and self.processes["worker"].poll() is None:
            raise RuntimeError("Worker already running")
        self.spawn("worker", ["-m", "backend.workflow.worker"])

    def stop_worker(self):
        self.stop_process("worker")

    def stop_process(self, name):
        process = self.processes.get(name)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def close(self):
        for name in ("api", "worker", "temporal"):
            self.stop_process(name)
        for log in self.logs:
            log.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--api-port", type=int, default=18201)
    parser.add_argument("--temporal-port", type=int, default=17241)
    parser.add_argument("--namespace", default="p2a-d01-r2-a")
    parser.add_argument("--queue", default="p2a-d01-r2-a")
    parser.add_argument("--origin", default="http://localhost:5173")
    args = parser.parse_args()
    stack = LocalStack(
        args.data_dir,
        args.api_port,
        args.temporal_port,
        args.namespace,
        args.queue,
        args.origin,
    )

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        stack.start()
        print(f"API {stack.url}; Origin {args.origin}; data {stack.root}", flush=True)
        while True:
            for name, process in stack.processes.items():
                if process.poll() is not None:
                    raise RuntimeError(f"{name} exited")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stack.close()


if __name__ == "__main__":
    main()
