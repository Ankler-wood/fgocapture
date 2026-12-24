"""离线自测：adb 查找顺序 / 内置 adb 兜底 / 非默认 MuMu 路径。
不启动 adb，不访问网络，不需要模拟器。
"""
from __future__ import annotations

import importlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
capture = importlib.import_module("capture")


def touch(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="fgocapture-adb-test-"))
    old = {
        "HERE": capture.HERE,
        "RES_DIR": capture.RES_DIR,
        "ADB_CANDIDATES": capture.ADB_CANDIDATES,
        "LDPLAYER_DIRS": capture.LDPLAYER_DIRS,
        "which": capture.shutil.which,
        "proc": capture._adb_from_processes,
        "reg": capture._adb_from_registry,
        "lnk": capture._adb_from_shortcuts,
        "sweep": capture._adb_from_drive_sweep,
        "exe": sys.executable,
        "env": {k: os.environ.get(k) for k in ("ADB", "ANDROID_HOME", "ANDROID_SDK_ROOT")},
    }
    try:
        outer = tmp / "FGOCapture-v1.0.6 非默认目录"
        inner = tmp / "AppData" / "Local" / "FGOCapture" / "app-123-deadbeef"
        outer.mkdir(parents=True)
        inner.mkdir(parents=True)

        for k in old["env"]:
            os.environ.pop(k, None)
        sys.executable = str(inner / "FGOCapture.exe")
        capture.HERE = outer
        capture.RES_DIR = inner
        capture.ADB_CANDIDATES = []
        capture.LDPLAYER_DIRS = []
        capture.shutil.which = lambda *a, **k: None
        capture._adb_from_processes = lambda: None
        capture._adb_from_registry = lambda: None
        capture._adb_from_shortcuts = lambda: None
        capture._adb_from_drive_sweep = lambda: None

        # 1) 用户外层目录没有 adb → 使用解包目录里的内置 adb
        bundled = inner / "adb" / "adb.exe"
        touch(bundled)
        got = capture.find_adb()
        assert got == str(bundled), ("bundled fallback", got)

        # 2) 外层 exe 旁放 adb 时优先于内置（用户可覆盖）
        local = outer / "adb.exe"
        touch(local)
        got = capture.find_adb()
        assert got == str(local), ("local override", got)

        # 3) 显式 --adb 优先；不存在的显式路径返回 None
        explicit = tmp / "指定 adb" / "adb.exe"
        touch(explicit)
        assert capture.find_adb(str(explicit)) == str(explicit)
        assert capture.find_adb(str(tmp / "no-such-adb.exe")) is None

        # 4) 非默认/带空格路径（模拟 MuMu Player 12 新目录）能经候选文件路径命中
        local.unlink()
        bundled.unlink()
        mumu = tmp / "自定义 安装" / "MuMu Player 12" / "shell" / "adb.exe"
        touch(mumu)
        capture.ADB_CANDIDATES = [str(mumu)]
        got = capture.find_adb()
        assert got == str(mumu), ("custom mumu path", got)

        # 5) 候选列表同时覆盖默认 MuMu Player 12 空格路径
        assert any("MuMu Player 12" in p for p in old["ADB_CANDIDATES"]), "missing MuMu Player 12 candidate"

        # 6) 直接给文件路径给 _adb_in 也能识别（修复前会被当目录）
        assert capture._adb_in([str(mumu)]) == str(mumu)

        print("selftest_adb: all PASS")
        return 0
    finally:
        capture.HERE = old["HERE"]
        capture.RES_DIR = old["RES_DIR"]
        capture.ADB_CANDIDATES = old["ADB_CANDIDATES"]
        capture.LDPLAYER_DIRS = old["LDPLAYER_DIRS"]
        capture.shutil.which = old["which"]
        capture._adb_from_processes = old["proc"]
        capture._adb_from_registry = old["reg"]
        capture._adb_from_shortcuts = old["lnk"]
        capture._adb_from_drive_sweep = old["sweep"]
        sys.executable = old["exe"]
        for k, v in old["env"].items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
