"""Start the demo server with isolated data for CI browser acceptance."""
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


def main():
    root = pathlib.Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="pvom-ci-server-") as tmp:
        env = os.environ.copy()
        env.update({"PVOM_DB": str(pathlib.Path(tmp) / "demo.db"), "NO_BROWSER": "1", "PVOM_HOST": "127.0.0.1"})
        proc = subprocess.Popen(
            [sys.executable, "-u", "-B", "backend/server.py"], cwd=root, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        try:
            deadline = time.monotonic() + 60
            base = None
            output = []
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    output.extend(proc.stdout.readlines())
                    raise RuntimeError("server exited before ready:\n" + "".join(output))
                line = proc.stdout.readline()
                if line:
                    output.append(line)
                    if "本机地址：http://" in line:
                        base = line.split("本机地址：", 1)[1].strip()
                        break
                else:
                    time.sleep(.1)
            if not base:
                raise RuntimeError("server startup timed out:\n" + "".join(output))
            ready = False
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(base + "/sim/online-south-control", timeout=2) as response:
                        ready = response.status == 200
                    if ready:
                        break
                except (OSError, urllib.error.URLError):
                    time.sleep(.25)
            if not ready:
                raise RuntimeError("server HTTP readiness check failed")
            child_env = env.copy()
            child_env["PVOM_BASE_URL"] = base
            npm = "npm.cmd" if os.name == "nt" else "npm"
            audit = subprocess.run([npm, "run", "test:ci"], cwd=root / "audit" / "browser", env=child_env)
            if audit.returncode:
                raise SystemExit(audit.returncode)
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


if __name__ == "__main__":
    main()
