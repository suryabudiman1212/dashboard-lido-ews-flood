"""
run.py
──────
Menjalankan worker polling LIDO (`worker.py --loop`) dan Dashboard (`app.py`)
sekaligus dalam satu perintah:
    .venv\\Scripts\\python.exe run.py
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    python_exe = sys.executable
    worker_cmd = [python_exe, str(ROOT / "worker.py"), "--loop"]
    app_cmd = [python_exe, str(ROOT / "app.py")]

    print("🚀 Memulai worker LIDO & Dashboard EWS Danau Lido (port 8051)...")
    worker_proc = subprocess.Popen(worker_cmd, cwd=str(ROOT))
    time.sleep(1)
    app_proc = subprocess.Popen(app_cmd, cwd=str(ROOT))

    try:
        while True:
            if app_proc.poll() is not None:
                return app_proc.returncode or 0
            if worker_proc.poll() is not None:
                print("⚠️ Worker berhenti; Dashboard tetap berjalan.")
                return app_proc.wait()
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n🛑 Menghentikan Dashboard & Worker...")
        for proc in (app_proc, worker_proc):
            if proc.poll() is None:
                proc.terminate()
        for proc in (app_proc, worker_proc):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
