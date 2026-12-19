"""Build and smoke-test the frozen Windows executable in an isolated directory."""
import os
import pathlib
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def dump_log(label, path, limit=40):
    """失败时把 exe 自身的输出打回 CI 日志，便于定位启动崩溃。"""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        print(f"--- {label}: unreadable ({exc}) ---")
        return
    print(f"--- {label}: last {min(len(lines), limit)} of {len(lines)} lines ---")
    for line in lines[-limit:]:
        print(line)


def main():
    root = pathlib.Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="pvom-ci-exe-", ignore_cleanup_errors=True) as tmp:
        temp = pathlib.Path(tmp)
        work = temp / "run"
        work.mkdir()
        env = os.environ.copy()
        env["PVOM_HOST"] = "127.0.0.1"
        env["NO_BROWSER"] = "1"
        build = subprocess.run(
            [os.environ.get("PYTHON", "python"), "-m", "PyInstaller", "--noconfirm", "--clean",
             "--distpath", str(temp / "dist"), "--workpath", str(temp / "build"), "pvom_exe.spec"],
            cwd=root, env=env,
        )
        if build.returncode:
            raise SystemExit(build.returncode)
        exe = temp / "dist" / "PVOM-Demo-V4.9.exe"
        if not exe.is_file():
            raise RuntimeError(f"PyInstaller output missing: {exe}")
        out_log = temp / "exe-stdout.log"
        err_log = temp / "exe-stderr.log"
        with open(out_log, "wb") as out, open(err_log, "wb") as err:
            proc = subprocess.Popen([str(exe)], cwd=work, env=env, stdout=out, stderr=err)
        try:
            deadline = time.monotonic() + 90
            base = None
            control = None
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError("EXE exited before serving HTTP")
                for port in range(8000, 8030):
                    candidate = f"http://127.0.0.1:{port}"
                    try:
                        with urllib.request.urlopen(candidate + "/sim/online-south-control", timeout=0.4) as response:
                            if response.status == 200:
                                base, control = candidate, response.read()
                                break
                    except (OSError, urllib.error.URLError):
                        continue
                if base:
                    break
                time.sleep(.25)
            if not base or control is None:
                raise RuntimeError("EXE HTTP startup timed out")

            def get(path):
                with urllib.request.urlopen(base + path, timeout=15) as response:
                    return response.status, response.headers, response.read()

            if b"/sim/online-kubuqi-south?embed=1" not in control:
                raise AssertionError("EXE control page does not reference embedded south console")
            status, headers, south = get("/sim/online-kubuqi-south?embed=1")
            if status != 200 or b"SIMULATED DOCK CAM" not in south or b"SIMULATED THERMAL" not in south:
                raise AssertionError("EXE south console smoke check failed")
            status, headers, model = get("/sim/assets/kubush-pv-01-stageC.glb")
            if status != 200 or headers.get_content_type() != "model/gltf-binary" or model[:4] != b"glTF":
                raise AssertionError("EXE tracked GLB asset smoke check failed")
            print("PASS: frozen EXE served control page, south simulation, and tracked GLB")
        except BaseException:
            dump_log("EXE stdout", out_log)
            dump_log("EXE stderr", err_log)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)


if __name__ == "__main__":
    main()
