"""Capture representative app screens with a local headless Chrome/Edge and demo data."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs/assets"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request_json(url: str, method: str = "GET") -> dict:
    req = Request(url, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))


def browser_binary() -> str:
    for name in ("msedge.exe", "chrome.exe", "google-chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    raise FileNotFoundError("Install Chrome/Edge or set it on PATH to capture app screenshots.")


def wait_ready(url: str, process: subprocess.Popen, log: Path) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Local server exited; inspect {log}")
        try:
            with urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(.5)
    raise TimeoutError(f"Timed out waiting for {url}; inspect {log}")


def capture(browser: str, url: str, path: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="reconguard-browser-") as profile:
        cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run",
               "--no-default-browser-check", "--hide-scrollbars", "--window-size=1440,1000",
               "--virtual-time-budget=6000", f"--user-data-dir={profile}",
               f"--screenshot={path}", url]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                timeout=150, check=False)
        if result.returncode:
            raise RuntimeError(f"Browser screenshot failed ({result.returncode}): {result.stderr[-1500:]}")
    if not path.exists() or path.stat().st_size == 0:
        raise RuntimeError(f"Browser did not write screenshot: {path}")


def main() -> None:
    browser = browser_binary()
    ASSETS.mkdir(parents=True, exist_ok=True)
    api_port, web_port = free_port(), free_port()
    api, web = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
    env = os.environ.copy()
    env.update({"RECONLENS_TEST_SQLITE": "1", "RECONGUARD_EMBEDDING_BACKEND": "fallback_ngram_hash",
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "NEXT_PUBLIC_API_BASE_URL": api,
                "RECONGUARD_CORS_ORIGINS": f"http://127.0.0.1:{web_port}",
                "NEXT_DIST_DIR": f".next/capture-{web_port}"})
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    tsconfig = ROOT / "frontend/tsconfig.json"
    original_tsconfig = tsconfig.read_bytes()
    api_log = (logs / "screenshot_api.log").open("w", encoding="utf-8")
    web_log = (logs / "screenshot_web.log").open("w", encoding="utf-8")
    api_proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app.api.main:app",
                                 "--host", "127.0.0.1", "--port", str(api_port)],
                                cwd=ROOT, env=env, stdout=api_log, stderr=subprocess.STDOUT)
    web_proc = None
    try:
        wait_ready(api + "/health", api_proc, logs / "screenshot_api.log")
        # Seed exception and reconciliation examples through the same demo API used by the frontend.
        request_json(api + "/demo-datasets/discrepancies-exceptions/process", "POST")
        batch = request_json(api + "/demo-datasets/balanced-portfolio/process", "POST")
        batch_id = batch["batch_id"]
        decisions = request_json(api + f"/batches/{batch_id}/decisions")["decisions"]
        if not decisions:
            raise RuntimeError(f"The balanced demo produced no decision detail: {batch.get('summary')}")
        decision_id = decisions[0]["decision_id"]
        web_proc = subprocess.Popen(["npm.cmd", "--prefix", "frontend", "run", "dev", "--", "--hostname",
                                     "127.0.0.1", "--port", str(web_port)],
                                    cwd=ROOT, env=env, stdout=web_log, stderr=subprocess.STDOUT, shell=False)
        wait_ready(web, web_proc, logs / "screenshot_web.log")
        routes = {
            "batch-dashboard.png": f"/batches/{batch_id}",
            "decision-detail.png": f"/decisions/{decision_id}",
            "review-queue.png": "/reviews",
            "exception-intelligence.png": "/exceptions",
        }
        for filename, route in routes.items():
            capture(browser, web + route, ASSETS / filename)
        print(json.dumps({"batch_id": batch_id, "decision_id": decision_id,
                          "screenshots": [f"docs/assets/{name}" for name in routes]}, indent=2))
    finally:
        if web_proc and web_proc.poll() is None:
            web_proc.terminate()
            try:
                web_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                web_proc.kill(); web_proc.wait(timeout=5)
        if api_proc.poll() is None:
            api_proc.terminate()
            try:
                api_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                api_proc.kill(); api_proc.wait(timeout=5)
        api_log.close()
        web_log.close()
        # Next.js adds generated type paths to tsconfig when a custom distDir is used.
        tsconfig.write_bytes(original_tsconfig)


if __name__ == "__main__":
    main()
