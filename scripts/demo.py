"""Run a disposable, loopback-only evaluation stack with native PostgreSQL."""

import argparse
import hashlib
import hmac
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx


def manual_payments(secret):
    """Sign synthetic orders in this disposable demo only."""
    while True:
        oid = input("Paste the order ID (or quit): ").strip()
        if oid == "quit":
            return
        if len(oid) != 32 or any(ch not in "0123456789abcdef" for ch in oid):
            print("Copy the 32-character id from POST /api/orders.")
            continue
        amount = input("Order total [25000]: ").strip() or "25000"
        if not amount.isascii() or not amount.isdecimal() or len(amount) > 12:
            print("Use an integer amount.")
            continue
        body = json.dumps(
            {
                "id": uuid.uuid4().hex,
                "type": "payment.succeeded",
                "data": {"order_id": oid, "amount": int(amount)},
            },
            separators=(",", ":"),
        )
        timestamp = str(int(time.time()))
        digest = hmac.new(
            secret.encode(), (timestamp + "." + body).encode(), hashlib.sha256
        ).hexdigest()
        print("X-Signature (valid for five minutes)")
        print(f"t={timestamp},v1={digest}")
        print("Exact request body (keep this on one line)")
        print(body, flush=True)


def available_port(preferred=0):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


def run(mode):
    binary = shutil.which("initdb")
    if not binary:
        binary = os.getenv("PG_BIN", r"C:\Program Files\PostgreSQL\18\bin")
        folder = Path(binary)
    else:
        folder = Path(binary).parent
    if not any((folder / name).is_file() for name in ("initdb", "initdb.exe")):
        raise SystemExit("Install PostgreSQL or set PG_BIN to its bin directory.")
    with TemporaryDirectory(prefix="tomato-demo-") as tmp:
        root = Path(tmp)
        password = secrets.token_hex(24)
        pw = root / "pwd"
        pw.write_text(password + "\n")
        db = str(root / "pg")
        port = available_port()
        env = dict(
            os.environ,
            DATABASE_URL=f"postgresql://tomato:{password}@127.0.0.1:{port}/postgres",
            JWT_SECRET=secrets.token_hex(32),
            WEBHOOK_SECRET=secrets.token_hex(32),
            POOL_SIZE="6",
            ENABLE_EVAL="1",
            POSTGIS="0",
            OPENAI_API_KEY="",
            AI_PROVIDER="auto",
            OLLAMA_BASE_URL="http://127.0.0.1:11434",
            TOMATO_OLLAMA=os.getenv("TOMATO_OLLAMA", "qwen2.5:7b")
            if mode == "studio"
            else "",
        )
        subprocess.run(
            [
                str(folder / "initdb"),
                "-U",
                "tomato",
                "-D",
                db,
                "-A",
                "scram-sha-256",
                "--pwfile=" + str(pw),
                "--locale=C",
                "-E",
                "UTF8",
            ],
            check=True,
        )
        pw.unlink()
        pg = [str(folder / "pg_ctl"), "-D", db]
        subprocess.run(
            pg + ["-l", str(root / "pg.log"), "-o", f"-h 127.0.0.1 -p {port}", "start"],
            check=True,
        )
        http_port = available_port(
            8010
            if mode == "studio"
            else 8000
            if mode in ("live", "dashboard", "manual")
            else 0
        )
        base = "http://127.0.0.1:" + http_port
        env["BASE_URL"] = base
        services = []
        python = [sys.executable, "-m"]
        try:
            if mode == "test":
                subprocess.run(
                    [
                        str(folder / "createdb"),
                        "-h",
                        "127.0.0.1",
                        "-p",
                        port,
                        "-U",
                        "tomato",
                        "tomato_test",
                    ],
                    env=dict(env, PGPASSWORD=password),
                    check=True,
                )
                env["TEST_DATABASE_URL"] = (
                    env["DATABASE_URL"].rsplit("/", 1)[0] + "/tomato_test"
                )
                subprocess.run(python + ["pytest", "-q"], env=env, check=True)
                return
            for args in [
                ["app.worker"],
                [
                    "uvicorn",
                    "scripts.studio:app" if mode == "studio" else "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    http_port,
                    "--no-access-log",
                ],
            ]:
                services.append(subprocess.Popen(python + args, env=env))
            for _ in range(100):
                if any(p.poll() is not None for p in services):
                    raise RuntimeError("Service failed to start")
                try:
                    if httpx.get(base + "/health", timeout=1).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
            else:
                raise TimeoutError("API not ready")
            if mode == "studio":
                print(f"Dispatch studio: {base}/dashboard   Ctrl+C to stop", flush=True)
                while all(p.poll() is None for p in services):
                    time.sleep(1)
            elif mode in ("stream", "timeout"):
                env["CHECK_TIMEOUT"] = "1" if mode == "timeout" else "0"
                subprocess.run(python + ["scripts.check_stream"], env=env, check=True)
            elif mode in ("200", "300"):
                subprocess.run(
                    python
                    + [
                        "scripts.simulate",
                        "--url",
                        base,
                        "--orders",
                        mode,
                        "--seconds",
                        "120" if mode == "300" else "60",
                    ],
                    env=env,
                    check=True,
                )
            else:
                print(
                    "Temporary local admin credentials for this session only",
                    flush=True,
                )
                subprocess.run(
                    python + ["scripts.issue", "admin"],
                    env=dict(env, POOL_SIZE="1"),
                    check=True,
                )
                print(
                    base
                    + "/dashboard   "
                    + base
                    + "/docs   Ctrl+C stops and discards demo data.",
                    flush=True,
                )
                if mode == "manual":
                    manual_payments(env["WEBHOOK_SECRET"])
                    return
                subprocess.run(
                    python
                    + [
                        "scripts.simulate",
                        "--url",
                        base,
                        "--orders",
                        "100" if mode == "live" else "10",
                        "--riders",
                        "5",
                        "--seconds",
                        "600" if mode == "live" else "15",
                        *(["--walkthrough"] if mode == "live" else []),
                    ],
                    env=env,
                    check=True,
                )
                while all(p.poll() is None for p in services):
                    time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            for service in services:
                if service.poll() is None:
                    service.terminate()
                service.wait()
            subprocess.run(pg + ["stop", "-m", "fast"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode",
        nargs="?",
        default="dashboard",
        choices=[
            "studio",
            "dashboard",
            "stream",
            "200",
            "300",
            "test",
            "live",
            "timeout",
            "manual",
        ],
    )
    run(parser.parse_args().mode)
