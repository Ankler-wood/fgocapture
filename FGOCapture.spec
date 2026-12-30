# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包脚本：把 capture.py + mitmproxy + fgo_addon 打成一个 exe。

用法（在 fgo-capture 目录下）：
    .venv\\Scripts\\pyinstaller.exe FGOCapture.spec --noconfirm
产物：dist\\FGOCapture.exe（单文件，双击即用）
"""
from PyInstaller.utils.hooks import collect_all, collect_submodules
from pathlib import Path as _Path

datas, binaries, hiddenimports = [], [], []

# mitmproxy 及其运行时要的第三方包：它们大量使用动态导入/data 文件，
# 必须整包收进去，否则运行时报 ModuleNotFoundError。
PACKAGES = [
    "mitmproxy",
    "mitmproxy_rs",
    "mitmproxy_windows",
    "aioquic",
    "publicsuffix2",
    "pydivert",
    "pylsqpack",
    "brotli",
    "ldap3",
    "kaitaistruct",
    "ruamel.yaml",
    "wsproto",
    "h2",
    "hpack",
    "hyperframe",
    "h11",
    "sortedcontainers",
    "service_identity",
    "pyopenssl",
    "OpenSSL",
    "cryptography",
    "cffi",
    "flask",
    "werkzeug",
    "argon2",
    "bcrypt",
    "click",
    "tornado",
]
for pkg in PACKAGES:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as exc:  # 某个包没装/无数据也不要紧
        print("collect_all skipped %s: %r" % (pkg, exc))

hiddenimports += collect_submodules("mitmproxy")
hiddenimports += collect_submodules("mitmproxy.addons")
hiddenimports += collect_submodules("mitmproxy.proxy")
hiddenimports += ["make_import", "fgo_addon"]

# 抓包插件本身要以真实文件形式给 mitmproxy 的 -s 参数
datas += [("fgo_addon.py", ".")]

# 随包内置 adb 及 Windows DLL，启动时由 capture.py 的 find_adb 直接从 _MEIPASS/adb 使用；
# 这样程序即使解包在 AppData\Local\FGOCapture\app-... 且朋友电脑没有全局 adb/模拟器未启动，
# 也能正常抓包，不再依赖模拟器安装路径。
_adb_vendor = _Path.cwd() / "tools" / "vendor" / "adb"
for _name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"):
    _f = _adb_vendor / _name
    if _f.is_file():
        datas += [(str(_f), "adb")]

datas.append(("probe_addon.py", "."))
datas = [(f, dest) for f, dest in datas if not {"test","tests"}.intersection(_Path(dest).parts)]
# Build hooks are inputs to the freezer, never runtime packages. Avoid
# collecting their import graph (including the PyInstaller build tools).
build_only = ("mitmproxy_rs._pyinstaller", "mitmproxy.utils.pyinstaller")
hiddenimports = [name for name in hiddenimports
                 if not any(name == p or name.startswith(p + ".") for p in build_only)]
datas = [(f, dest) for f, dest in datas
         if not any(_Path(dest).as_posix().startswith(p.replace(".", "/")) for p in build_only)]
a = Analysis(
    ["capture.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[*build_only, "PyInstaller", "matplotlib", "numpy", "pandas", "PIL", "pytest", "IPython"],
    noarchive=False,
)
import sys
sys.path.insert(0,str(_Path.cwd()/"tools"))
from release_filter import sanitize
sanitize(a)
pyz = PYZ(a.pure)

# FGO_ONEDIR=1 时打「文件夹版」（启动快、便于排查），否则打单文件 exe
import os as _os

if _os.environ.get("FGO_ONEDIR") == "1":
    exe = EXE(
        pyz, a.scripts, [], exclude_binaries=True,
        name="FGOCapture", debug=False, strip=False, upx=False, console=True,
    )
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
                   name="FGOCapture")
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="FGOCapture",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=True,
        icon=None,
    )
