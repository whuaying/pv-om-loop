# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 单文件 exe 打包配置。

构建：python -m PyInstaller --noconfirm --clean pvom_exe.spec
产物：dist/PVOM-Demo-V4.9.1.exe

打包策略：
- 业务 Python 源码（backend/teamkit/pv_inspection_sim）以原始文件形式随包解出，不编进 PYZ。
  这些模块用 Path(__file__) 定位 data/、fixtures/、teamkit/shared 等资源，保留源码路径最稳妥。
- web/dist、frontend、离线三维工作台 HTML、演示数据作为数据文件一起打进 exe。
- 运行时的 SQLite 数据库 runs/ 跟着 exe 所在目录走；缓存写在临时解包目录，退出即清理。
"""
from pathlib import Path

ROOT = Path(SPECPATH).resolve()

BACKEND_MODULES = [
    "evidence_datasets", "admin", "air_quality", "asset_book", "cdse", "cn_services", "cog_reader",
    "command_center", "decision", "fusion", "history", "local_env", "operations",
    "pilot", "planner_store", "power_baseline", "reference_data", "rehearsal",
    "remote_sensing", "reset_client", "role_demo", "server", "weather", "tokendance",
]


def tree(rel_dir, dest_dir=None, exts=None):
    """把相对目录下的源码文件按原相对路径加入 data。"""
    base = ROOT / rel_dir
    dest_root = dest_dir or rel_dir
    out = []
    for f in sorted(base.rglob("*")):
        if not f.is_file():
            continue
        if "__pycache__" in f.parts or f.suffix in (".pyc", ".pyo"):
            continue
        if exts is not None and f.suffix not in exts:
            continue
        rel = f.relative_to(base).as_posix()
        parent = Path(rel).parent.as_posix()
        dest = f"{dest_root}/{parent}" if parent not in ("", ".") else dest_root
        out.append((str(f), dest))
    return out


datas = []
datas += tree("backend", exts={".py"})
datas += [(str(f), "backend/fixtures") for f in (ROOT / "backend" / "fixtures").iterdir() if f.is_file()]
datas += tree("teamkit", exts={".py", ".json", ".md"})
datas += tree("pv_inspection_sim", exts={".py", ".json", ".md"})
datas += tree("web/dist")
datas += tree("frontend")
datas += [
    (str(ROOT / "deliverables" / "command-v49.html"), "deliverables"),
    (str(ROOT / "deliverables" / "007_kubuqi_real_station_layout" / "m3_real_station_console_3d_dual.html"),
     "deliverables/007_kubuqi_real_station_layout"),
    (str(ROOT / "deliverables" / "005_kubuqi_pv_inspection_round2" / "m3_console_3d_dual.html"),
     "deliverables/005_kubuqi_pv_inspection_round2"),
    (str(ROOT / "deliverables" / "008_kubuqi_south" / "inspection_console.html"),
     "deliverables/008_kubuqi_south"),
    (str(ROOT / "deliverables" / "012_online_sim_coverage" / "south_sim_control_center.html"),
     "deliverables/012_online_sim_coverage"),
    (str(ROOT / "deliverables" / "012_online_sim_coverage" / "assets" / "KUBUSH-PV-01_stageC.glb"),
     "deliverables/012_online_sim_coverage/assets"),
    (str(ROOT / "deliverables" / "010_kubuqi_airground" / "results" / "layers_008.json"),
     "deliverables/010_kubuqi_airground/results"),
    (str(ROOT / "data" / "remote" / "ndvi-latest.json"), "data/remote"),
]

excludes = BACKEND_MODULES + ["torch", "torchvision", "tensorflow", "pandas", "matplotlib", "teamkit", "pv_inspection_sim", "tkinter", "unittest", "pydoc",
                              "doctest", "distutils", "setuptools", "pip"]


def scan_imports(paths):
    """业务源码不进 PYZ，它们用到的标准库/第三方模块要显式列为 hiddenimports。"""
    import ast
    found = set()
    for f in paths:
        try:
            tree = ast.parse(Path(f).read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module)
    return found


app_sources = [str(f) for f in (ROOT / "backend").glob("*.py")]
app_sources += [str(f) for f in (ROOT / "teamkit").rglob("*.py")]
app_sources += [str(f) for f in (ROOT / "pv_inspection_sim").glob("*.py")]
app_sources += [str(f) for f in (ROOT / "pv_inspection_sim" / "integration").glob("*.py")]
app_sources += [str(f) for f in (ROOT / "pv_inspection_sim" / "airground").glob("*.py")]
app_sources = [p for p in app_sources if "test_" not in Path(p).name and not Path(p).name.startswith("check_")]
hiddenimports = []
for name in sorted(scan_imports(app_sources)):
    root = name.split(".")[0]
    # teamkit tools use sibling imports. Their Python sources are in datas.
    if root in excludes or root in ("__future__", "mock", "terrain", "scene", "gis"):
        continue
    hiddenimports.append(name)
hiddenimports += ["keyring.backends.Windows", "keyring.backends.fail", "keyring.backends.null"]

a = Analysis(
    ["pvom_exe.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PVOM-Demo-V4.9.1",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    runtime_tmpdir=".",
)
