#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""capture.py —— FGO 三服多模拟器抓包编排器（Windows + 雷电/MuMu/夜神/BlueStacks）。

无参数进入检测窗口。实际启动前复查系统及权限，按实例检查代理、映射和还原结果。

用法见 README.md，最常用：
    run.bat                     # 列出计划，确认后才开始
    run.bat --list              # 只看设备识别结果，不动任何设置
    run.bat --duration 60       # 抓 60 秒后自动停
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import instances
import guidance as guide
import server_names as names
import diagnostics
import copy
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

FROZEN = bool(getattr(sys, "frozen", False))
NO_WINDOW = getattr(subprocess,"CREATE_NO_WINDOW",0) if len(sys.argv)==1 or sys.argv[1:2]==["--mitmdump"] else 0
CANDIDATE = "1.0.8"
assert CANDIDATE==diagnostics.VERSION
MIN_REVERSE_SDK = 21
if FROZEN:
    # 打包成 exe 后：程序本体在解包目录，可写的 conf/out 放回「exe 所在目录」
    HERE = Path(os.environ.get("FGO_APP_BASE") or Path(sys.executable).resolve().parent)
    RES_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    HERE = Path(__file__).resolve().parent
    RES_DIR = HERE
ADDON = RES_DIR / "fgo_addon.py"
CONFDIR = HERE / "conf"
CA_DIR_REMOTE = "/data/local/tmp/fgo_cacerts"

# 已知的客户端 → (key, 显示名)。注意顺序：华为服包名里同时含 bilibili 和 huawei。
PACKAGE_RULES = [
    ("huawei", names.CHANNEL, ("com.bilibili.fgo.huawei", "com.huawei.fgo")),
    ("jp", names.JAPAN, ("com.aniplex.fategrandorder",)),
    ("bilibili", names.ANDROID, ("com.bilibili.fatego",)),
]

# 简中服各渠道的包名后缀 -> 显示名（com.bilibili.fgo.<后缀>）
CN_CHANNELS = dict.fromkeys((
    "huawei", "honor", "xiaomi", "mi", "oppo", "vivo", "yyb", "tencent", "tx",
    "4399", "9game", "uc", "meizu", "samsung", "lenovo", "baidu", "360", "sogou", "mumu",
), names.CHANNEL)
CN_CHANNELS.update(bilibili=names.ANDROID, bili=names.ANDROID)

# A shared caption must never decide what can run together. Retain legacy alias
# exclusions without changing --map / --only keys or the engine label.
CHANNEL_ALIASES = {"mi":"xiaomi", "tx":"yyb", "tencent":"yyb", "bili":"bilibili"}

# 兜底：按包名关键字猜（顺序有意义）
NAME_RULES = [
    ("us", names.OTHER, "fategrandorder.en"),
    ("kr", names.OTHER, "fategrandorderkr"),
    ("kr", names.OTHER, "fategrandorder.kr"),
    ("tw", names.TRADITIONAL, "fategrandch"),
    ("tw", names.TRADITIONAL, "fgetw"),
    ("tw", names.TRADITIONAL, "komoe"),
    ("huawei", names.CHANNEL, "huawei"),
    ("jp", names.JAPAN, "fategrandorder"),
    ("jp", names.JAPAN, "aniplex"),
    ("bilibili", names.ANDROID, "fatego"),
    ("bilibili", names.ANDROID, "biligame"),
]

ADB_CANDIDATES = [
    r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe",
    r"%ANDROID_HOME%\platform-tools\adb.exe",
    r"%ANDROID_SDK_ROOT%\platform-tools\adb.exe",
    # MuMu 12 新安装器（含空格路径）与旧版目录
    r"%ProgramFiles%\Netease\MuMu Player 12\shell\adb.exe",
    r"%ProgramFiles%\Netease\MuMu Player 12\nx_main\adb.exe",
    r"%ProgramFiles(x86)%\Netease\MuMu Player 12\shell\adb.exe",
    r"%ProgramFiles%\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"%ProgramFiles%\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
    r"%ProgramFiles(x86)%\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"%LOCALAPPDATA%\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"D:\Program Files\Netease\MuMu Player 12\shell\adb.exe",
    r"D:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
    r"C:\leidian\LDPlayer9\adb.exe",
    r"D:\leidian\LDPlayer9\adb.exe",
    r"D:\LDPlayer\LDPlayer9\adb.exe",
    r"C:\LDPlayer\LDPlayer9\adb.exe",
    r"C:\leidian\LDPlayer14\adb.exe",
    r"D:\leidian\LDPlayer14\adb.exe",
    r"C:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"D:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"C:\Program Files\Nox\bin\adb.exe",
    r"C:\Program Files (x86)\Nox\bin\adb.exe",
    r"C:\Program Files\BlueStacks_nxt\HD-Adb.exe",
    r"C:\Program Files\BlueStacks\HD-Adb.exe",
    r"C:\Program Files (x86)\BlueStacks\HD-Adb.exe",
    r"C:\Program Files\Microvirt\MEmu\adb.exe",
    r"C:\Program Files (x86)\Microvirt\MEmu\adb.exe",
    r"C:\Program Files\Tencent\GameLoop\adb.exe",
    r"C:\Program Files (x86)\Tencent\GameLoop\adb.exe",
    r"%LOCALAPPDATA%\Programs\GameLoop\adb.exe",
]
LDPLAYER_DIRS = [r"C:\leidian\LDPlayer9", r"D:\leidian\LDPlayer9",
                 r"D:\LDPlayer\LDPlayer9", r"C:\LDPlayer\LDPlayer9"]

# 各模拟器的 adb 端口（找不到设备时逐个握手）
ADB_PORT_HINTS = [
    5555, 5557, 5559,            # 雷电 / BlueStacks 常规
    16384, 16416, 16448, 16480, 16512,  # MuMu 实例提示，版本另读 SDK
    7555,                        # MuMu 6
    62001, 62025,                # 夜神
    21503,                       # MEmu
]

# 这些域名不做中间人，直接盲转发（CONNECT 隧道）。
# 原因：华为 HMS / bilibili SDK / bugly 等是 Java 实现且大多带证书绑定，
# 强行解密只会让它们握手失败；而我们要的是 FGO 本体（Unity/libcurl）的接口。
# 用 --ignore 可以覆盖。
IGNORE_HOSTS = [
    # 华为 / HMS 全家桶：登录靠它们，必须原样放过
    r".*\.huawei\.com", r".*\.huawei\.net", r".*\.huawei\.cn",
    r".*\.hicloud\.com", r".*\.hisdatav\.com", r".*\.dbankcdn\.com",
    r".*\.dbankcloud\.cn", r".*\.dbankcloud\.com", r".*\.hianswer\.net",
    r".*\.hispace\.com", r".*\.hiviewdfx\.com", r".*\.hwccpc\.com",
    r".*\.hihonor\.com", r".*\.honor\.com", r".*\.hwcdn\.net",
    # 渠道 / 门户 / 第三方 SDK
    r".*\.biligame\.com",
    r".*-sdk-app-api\.biligame\.net",
    r".*-sdkcenter-login.*",
    r".*-log\.biligame\.net",
    r".*\.biliapi\.com",
    r"bugly\.qq\.com",
    r".*\.umeng\.com",
    r"middledata\.ldmnq\.com",
    # 资源 CDN：动辄几 MB~几百 MB，解密没意义还拖慢游戏
    r"cdn\.data\.fate-go\.jp",
    r"masterdata-update\.fate-go\.jp",
    r"view\.fate-go\.jp",
    r".*-patch-fate\.biligame\.net",
]


# ----------------------------------------------------------------- 小工具

def run(cmd: List[str], timeout: int = 30, env: Optional[dict] = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",creationflags=NO_WINDOW,
                              errors="replace", timeout=timeout, env=env)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", "not found")
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        return subprocess.CompletedProcess(cmd, 124, out, "timeout")


def free_port(start: int) -> int:
    for port in range(start, start + 200):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise RuntimeError("找不到空闲端口")


def open_ports(ports: List[int], timeout: float = 0.35) -> List[int]:
    """并行探测哪些本机端口在监听（比逐个 adb connect 快得多）。"""
    def probe(port: int) -> bool:
        with socket.socket() as sock:
            sock.settimeout(timeout)
            return sock.connect_ex(("127.0.0.1", port)) == 0

    alive: List[int] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, len(ports) or 1)) as pool:
        for port, ok in zip(ports, pool.map(probe, ports)):
            if ok:
                alive.append(port)
    return alive


KNOWN_DISPLAY = {k: d for k, d, _ in PACKAGE_RULES}
for _suffix, _disp in CN_CHANNELS.items():
    KNOWN_DISPLAY.setdefault(_suffix, _disp)
KNOWN_DISPLAY.update({"cn_channel": names.CHANNEL, "unknown": "未识别FGO",
                      "us": names.OTHER, "tw": names.TRADITIONAL, "kr": names.OTHER})


def display_for(key: str) -> str:
    return KNOWN_DISPLAY.get(key, "未识别FGO")


ADB_NAMES = ("adb.exe", "HD-Adb.exe")
EMULATOR_DIR_HINTS = ("ldplayer", "leidian", "mumu", "nemu", "nox", "bluestacks",
                      "memu", "microvirt", "netease", "gameloop", "txgameassistant",
                      "雷电", "夜神", "逍遥", "腾讯手游助手")
EMULATOR_PROC_PAT = (
    "dnplayer|dnmultiplayer|ldplayer|MuMuPlayer|MuMuPlayerGlobal|MuMuNx|"
    "MuMuRemote|MuMuVMM|NemuPlayer|Nox|NOX|HD-Player|BlueStacks|HD-Adb|"
    "MEmu|MEmuConsole|GameLoop|AndroidEmulator|txgameassistant"
)
PS_UTF8 = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"


def _adb_in(dirs) -> Optional[str]:
    """在若干候选目录里找 adb.exe（含常见子目录）。"""
    seen = set()
    adb_names_lower = {n.lower() for n in ADB_NAMES}
    for raw in dirs:
        try:
            base = Path(os.path.expandvars(str(raw)))
        except Exception:
            continue
        if base.is_file():
            if base.name.lower() in adb_names_lower:
                return str(base)
            continue
        if base.suffix.lower() in (".exe", ".dll"):
            continue
        for sub in ("", "shell", "bin", "nx_main", "nx_device\\12.0\\shell",
                    "platform-tools", "sdk\\platform-tools", "tools", "adb"):
            d = (base / sub) if sub else base
            key = str(d).lower()
            if key in seen:
                continue
            seen.add(key)
            for name in ADB_NAMES:
                p = d / name
                try:
                    if p.is_file():
                        return str(p)
                except OSError:
                    continue
    return None


def _adb_from_processes() -> Optional[str]:
    """从正在运行的模拟器进程路径推断 adb.exe（对自定义安装目录最有效）。"""
    paths = []
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
            ]

        snap = k.CreateToolhelp32Snapshot(0x2, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None
        try:
            pe = PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = k.Process32FirstW(snap, ctypes.byref(pe))
            while ok:
                if re.search(EMULATOR_PROC_PAT, pe.szExeFile, re.I):
                    h = k.OpenProcess(0x1000, False, pe.th32ProcessID)
                    if h:
                        try:
                            buf = ctypes.create_unicode_buffer(1024)
                            n = wintypes.DWORD(len(buf))
                            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                                paths.append(buf.value)
                        finally:
                            k.CloseHandle(h)
                ok = k.Process32NextW(snap, ctypes.byref(pe))
        finally:
            k.CloseHandle(snap)
    except Exception:
        paths = []
    dirs = []
    for p in paths:
        if not p.lower().endswith(".exe"):
            continue
        base = Path(p).parent
        # MuMuNxDevice 在 nx_device\12.0\shell\ 下，adb 在安装根 shell\，向上找几层
        up = base
        for _ in range(5):
            dirs += [up, up / "shell", up / "bin", up / "nx_main",
                     up / "nx_device" / "12.0" / "shell"]
            if up.parent == up:
                break
            up = up.parent
    return _adb_in(dirs)


def _adb_from_registry() -> Optional[str]:
    """读卸载表里的安装位置（雷电的 InstallLocation 常为空，但 MuMu/Nox 有效）。"""
    ps = (
        PS_UTF8 +
        "$keys='HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
        "'HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
        "'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*';"
        "Get-ItemProperty $keys -ErrorAction SilentlyContinue | "
        "Where-Object { $_.DisplayName -match 'MuMu|LDPlayer|雷电|leidian|Nox|夜神|BlueStacks|MEmu|逍遥|Microvirt|GameLoop|腾讯手游助手|应用宝模拟器' } | "
        "ForEach-Object { $_.InstallLocation; $_.DisplayIcon; $_.UninstallString }"
    )
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-Command", ps], timeout=20)
    dirs = []
    for line in (out.stdout or "").splitlines():
        p = line.strip().strip('"')
        if not p:
            continue
        p = re.sub(r",\d+$", "", p).strip().strip('"')
        m = re.search(r'"([^"]+)"', p)
        if m:
            p = m.group(1)
        else:
            m2 = re.match(r"^(.+?\.(?:exe|ico|dll))(?:\s|$)", p, re.I)
            if m2:
                p = m2.group(1)
        try:
            cand = Path(os.path.expandvars(p))
        except Exception:
            continue
        dirs.append(cand.parent if cand.suffix.lower() in (".exe", ".ico", ".dll") else cand)
    return _adb_in(dirs)


def _adb_from_shortcuts() -> Optional[str]:
    """从桌面/开始菜单快捷方式找自定义安装目录（模拟器未运行也能兜底）。"""
    ps = (
        PS_UTF8 +
        "$sh=New-Object -ComObject WScript.Shell;"
        "$dirs=@([Environment]::GetFolderPath('Desktop'),"
        "[Environment]::GetFolderPath('CommonDesktopDirectory'),"
        "[Environment]::GetFolderPath('StartMenu'),"
        "[Environment]::GetFolderPath('CommonStartMenu'));"
        "Get-ChildItem -Path $dirs -Recurse -Filter *.lnk -ErrorAction SilentlyContinue | "
        "ForEach-Object { try { $s=$sh.CreateShortcut($_.FullName); "
        "if (($_.Name + ' ' + $s.TargetPath) -match 'MuMu|LDPlayer|雷电|leidian|Nox|夜神|"
        "BlueStacks|MEmu|逍遥|Microvirt|GameLoop|腾讯手游助手|应用宝模拟器') { "
        "$s.TargetPath; $s.WorkingDirectory } } catch {} }"
    )
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-Command", ps], timeout=20)
    dirs = []
    for line in (out.stdout or "").splitlines():
        p = line.strip().strip('"')
        if not p:
            continue
        try:
            cand = Path(os.path.expandvars(p))
        except Exception:
            continue
        base = cand.parent if cand.suffix.lower() in (".exe", ".lnk", ".ico") else cand
        up = base
        for _ in range(3):
            dirs += [up, up / "shell", up / "bin", up / "nx_main"]
            if up.parent == up:
                break
            up = up.parent
    return _adb_in(dirs)


def _adb_from_drive_sweep() -> Optional[str]:
    """兜底：在各盘符下按目录名关键字找（只扫 2 层，跳过系统目录硬骨头）。"""
    skip = {"windows", "$recycle.bin", "system volume information", "node_modules", ".git",
            "appdata", "programdata", "users"}
    candidates = []
    budget = 6000
    for letter in "CDEFGH":
        root = Path(letter + ":\\")
        try:
            if not root.exists():
                continue
            level1 = [d for d in root.iterdir() if d.is_dir()]
        except (OSError, PermissionError):
            continue
        for d1 in level1:
            name1 = d1.name.lower()
            if name1 in skip:
                continue
            budget -= 1
            hit1 = any(h in name1 for h in EMULATOR_DIR_HINTS)
            try:
                children = [d for d in d1.iterdir() if d.is_dir()]
            except (OSError, PermissionError):
                children = []
            if hit1:
                # D:\安装程序\雷电模拟器9 这种：父目录不像，子目录像
                candidates.append(d1)
                candidates.extend(children)
            for d2 in children:
                budget -= 1
                if budget < 0:
                    break
                if any(h in d2.name.lower() for h in EMULATOR_DIR_HINTS):
                    candidates.append(d2)
                    try:
                        candidates.extend([d for d in d2.iterdir() if d.is_dir()])
                    except (OSError, PermissionError):
                        pass
            if budget < 0:
                break
    return _adb_in(candidates[:80])


def find_adb(explicit: Optional[str] = None) -> Optional[str]:
    """按可靠性从高到低找 adb：参数 → 用户目录 → 内置 → PATH → 默认位置 → 进程/注册表/快捷方式 → 扫盘。"""
    if explicit:
        p = Path(os.path.expandvars(explicit))
        return str(p) if p.is_file() else None
    exe_dir = Path(sys.executable).resolve().parent
    # 1) 用户把 adb.exe 放在外层 FGOCapture.exe 旁边，可覆盖内置版本
    local = _adb_in([HERE, HERE / "platform-tools", HERE / "adb",
                     exe_dir, exe_dir / "adb"])
    if local:
        return local
    # 2) 随发布包内置的 adb（解包在 AppData\Local\FGOCapture\app-... 也不受影响）
    bundled = _adb_in([RES_DIR, RES_DIR / "adb", RES_DIR / "vendor" / "adb",
                       exe_dir, exe_dir / "adb"])
    if bundled:
        return bundled
    # 3) 环境变量 / PATH
    for env in ("ADB", "ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env)
        if val:
            found = _adb_in([Path(val), Path(val) / "platform-tools"])
            if found:
                return found
    which = shutil.which("adb")
    if which:
        return which
    # 4) 已知默认安装位置
    for raw in ADB_CANDIDATES + LDPLAYER_DIRS:
        found = _adb_in([Path(os.path.expandvars(raw))])
        if found:
            return found
    # 5) 正在运行的模拟器（对装在 D:\安装程序\xxx 这种自定义目录最有效）
    found = _adb_from_processes()
    if found:
        return found
    # 6) 注册表安装信息
    found = _adb_from_registry()
    if found:
        return found
    # 7) 桌面/开始菜单快捷方式
    found = _adb_from_shortcuts()
    if found:
        return found
    # 8) 扫盘兜底
    return _adb_from_drive_sweep()


# ----------------------------------------------------------------- 设备对象

@dataclass
class Device:
    serial: str
    model: str = ""
    android: str = ""
    root: bool = False
    packages: List[str] = field(default_factory=list)
    key: str = ""
    display: str = ""
    pkg: str = ""
    port: int = 0
    proxy_mode: str = ""
    outdir: Path = Path(".")
    engine: Optional[subprocess.Popen] = None
    sdk: int = 0
    emulator: str = "未知"
    existing_trust: bool = False
    connection: str = "device"
    issue: str = ""
    previous_proxy: str = ""
    binding: tuple = ()
    number: str = ""
    aliases: tuple = ()
    choices: list = field(default_factory=list)
    skipped: int = 0
    observed_region: Optional[str] = ""

    @property
    def channel_group(self):
        # Distinct unrecognized suffixes have a shared fallback key.
        return (CHANNEL_ALIASES.get(self.key,self.key), self.pkg if self.key=="cn_channel" else "")

    @property
    def client(self):
        return self.choice_name((self.key,self.display,self.pkg))

    def choice_name(self,choice):
        label=choice[1]
        same=[item for item in self.choices if item[1]==label]
        return f"应用 {same.index(choice)+1}  {label}" if len(same)>1 and choice in same else label

    @property
    def visible(self):
        if self.observed_region is None:
            return "区服待确认"
        return names.caption(self.observed_region) or self.client or "未识别FGO"

    @property
    def instance(self):
        return f"MuMu {self.number} 号" if self.number else self.emulator

    @property
    def counted(self):
        return bool(self.serial and self.connection=="device")

    def select_game(self, choice):
        if choice not in self.choices:
            raise RuntimeError("游戏渠道已变化，请重新检测。")
        self.key,self.display,self.pkg=choice
        self.observed_region=""

    @property
    def title(self) -> str:
        return "%s / %s" % (self.visible, self.serial)


def emulator_hint(props: str, packages: List[str]) -> str:
    """Display hint only. Phone model, transport ports and product numbers are not SDKs."""
    markers = props.lower()
    mumu = ("mumu" in markers or "nemu" in markers
            or any(p.startswith(("com.netease.nemu.", "com.mumu.launcher")) for p in packages))
    ld = ("ldplayer" in markers or "leidian" in markers or "雷电" in markers
          or any(p.startswith(("com.ldmnq.", "com.android.ld.")) for p in packages))
    if mumu and ld:
        return "冲突"
    return "MuMu" if mumu else "雷电" if ld else "未知"


def listener_hint(serial: str) -> str:
    """Read the local endpoint owner, not a product guess based on a port range."""
    m = re.fullmatch(r"(127\.0\.0\.1:|emulator-)([0-9]{1,5})", serial)
    if not m or os.name != "nt":
        return "未知"
    port = int(m[2]) + int(m[1] == "emulator-")
    system = Path(os.environ["SystemRoot"]) / "System32"
    rows = run([str(system/"netstat.exe"), "-ano", "-p", "tcp"], timeout=4)
    pids = {p[-1] for p in map(str.split, rows.stdout.splitlines())
            if len(p) == 5 and p[0] == "TCP" and p[2] == "0.0.0.0:0"
            and p[1] in ("127.0.0.1:%d" % port, "0.0.0.0:%d" % port) and p[-1].isdigit()}
    if rows.returncode or len(pids) != 1:
        return "未知"
    image = run([str(system/"WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile",
                 "-NonInteractive", "-Command", "(Get-Process -Id %d).Path" % int(pids.pop())], timeout=4)
    if image.returncode:
        return "未知"
    name = image.stdout.strip().lower().replace("\\", "/")
    if name.endswith(("/mumuvmmheadless.exe", "/nemuheadless.exe", "/mumunxdevice.exe")):
        return "MuMu"
    if name.endswith(("/ldvboxheadless.exe", "/ld9boxheadless.exe")) or re.search(
            r"/ldplayer\d*box/vboxnetnat\.exe$", name):
        return "雷电"
    return "未知"


@dataclass
class Assessment:
    device: Device
    status: str
    reason: str
    next_step: str
    ready: bool = False

    def identity(self):
        d = self.device
        return (d.serial,d.sdk,d.android,d.emulator,d.model,d.pkg,d.key,d.existing_trust,d.root,d.binding)


class Adb:
    def __init__(self, path: str):
        self.path = path

    def __call__(self, *args, timeout: int = 30) -> subprocess.CompletedProcess:
        return run([self.path, *[str(a) for a in args]], timeout=timeout)

    def devices(self) -> List[str]:
        proc = self("devices")
        self.unavailable = {}
        if proc.returncode or "List of devices" not in proc.stdout:
            raise guide.Problem("服务异常","本机 ADB 服务未返回有效列表。","检查本机服务和模拟器状态，再重新检测。")
        serials = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices"):
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                serials.append(parts[0])
            elif len(parts)>=2 and parts[1] in ("offline","unauthorized","authorizing","no","recovery","bootloader"):
                self.unavailable[parts[0]]=parts[1]
        if set(serials).intersection(self.unavailable):
            raise RuntimeError("同一地址的连接状态冲突，请刷新。")
        return list(dict.fromkeys(serials))

    def connect(self, port: int) -> bool:
        proc=self("connect", "127.0.0.1:%d" % port, timeout=4)
        return "refused" in (proc.stdout+proc.stderr).lower() or "10061" in (proc.stdout+proc.stderr)

    def shell(self, serial: str, command: str, timeout: int = 30) -> str:
        proc = self("-s", serial, "shell", command, timeout=timeout)
        return (proc.stdout or "") + (proc.stderr or "")

    def root(self, serial: str) -> bool:
        def uid():
            return self("-s",serial,"shell","id -u",timeout=10)
        probe=uid()
        if probe.returncode or probe.stderr.strip():
            raise guide.adb_problem(probe)
        if probe.stdout.strip()=="0":
            return True
        result=self("-s", serial, "root", timeout=15)
        if result.returncode or any(x in (result.stdout+result.stderr).lower()
                                   for x in ("disabled","not enabled","denied","production builds","not allowed","refused","unauthorized","not supported","rejected","timeout","timed out")):
            raise guide.root_problem(result)
        time.sleep(2)
        for _ in range(6):
            probe=uid()
            if not probe.returncode and not probe.stderr.strip() and probe.stdout.strip()=="0":
                return True
            if probe.returncode==124:
                raise guide.root_problem(probe)
            time.sleep(1)
        if probe.returncode or probe.stderr.strip():
            raise guide.adb_problem(probe)
        raise guide.root_problem(result)


# ----------------------------------------------------------------- 主流程

class Capture:
    def __init__(self, args):
        self.args = args
        self.journal=diagnostics.Journal(HERE)
        self.reported_failure=False
        self.adb = None
        self.devices: List[Device] = []
        self.picked_apps={}
        self.procs: List[subprocess.Popen] = []
        self.flags: Dict[str, dict] = {}
        self.cleanup_failed = False
        self.records={}
        self.verified=set()
        self.file_errors={}
        self.restore_errors={}
        self.phase="启动复查"
        self.current=None
        self.send=None
        self.cancel=None
        self.started=False
        self.touched=False
        self.engine_uncertain=False
        self.passive=False
        self.refused=False
        self.began=None
        self.guarded_output=set()
        self._mitmdump: Optional[str] = None
        self.exported: set = set()
        self.ignore_patterns: List[str] = (
            [p.strip() for p in args.ignore.split(",") if p.strip()]
            if getattr(args, "ignore", None) else list(IGNORE_HOSTS)
        )

    # ------------------------------------------------------------- 环境
    @property
    def mitmdump(self) -> str:
        if self._mitmdump is None:
            self._mitmdump = self._find_mitmdump()
        return self._mitmdump

    def _find_mitmdump(self) -> str:
        local = HERE / ".venv" / "Scripts" / "mitmdump.exe"
        if local.is_file():
            return str(local)
        which = shutil.which("mitmdump")
        if which:
            return which
        print("[!] 没找到 mitmdump，请先运行 setup_env.bat 安装依赖。")
        sys.exit(2)

    def engine_base(self) -> List[str]:
        """抓包引擎的启动命令。

        打包成 exe 后没有独立的 mitmdump.exe，就用自己再启动一个 `--mitmdump` 角色；
        源码运行时才去调 .venv 里的 mitmdump。
        """
        if FROZEN:
            return [sys.executable, "--mitmdump"]
        return [self.mitmdump]

    def _adb(self) -> Adb:
        path = find_adb(self.args.adb)
        if not path:
            raise guide.Problem("客户端缺失","电脑上未找到所选 ADB 客户端。",guide.CLIENT)
        adb=Adb(path)
        try:
            version=adb("version",timeout=5)
        except OSError:
            raise guide.Problem("客户端不可执行","电脑无法运行所选 ADB 程序。",guide.CLIENT) from None
        if version.returncode or "Android Debug Bridge version" not in version.stdout:
            raise guide.Problem("客户端异常","ADB 无法返回版本，文件可能损坏、缺少配套 DLL 或被占用。",guide.CLIENT)
        adb.version=next((m[1] for line in version.stdout.splitlines()
                        if (m:=re.match(r"Version ([0-9.]+)",line))),"可用")
        return adb

    def _routes(self, selected):
        online=self.adb.devices()
        states=dict.fromkeys(online,"device")
        states.update(getattr(self.adb,"unavailable",{}))
        routes,blocked=instances.inventory(states,run)
        if selected:
            for serial in selected:
                if serial in blocked:
                    raise guide.Problem("地址冲突","该地址共享或无法核实归属。","请重新检测并选择独立实例。")
                if serial not in online:
                    if states.get(serial) in ("unauthorized","authorizing"):
                        raise guide.Problem("等待授权","模拟器尚未授权 ADB。","核实自己的电脑和实例后处理授权。")
                    raise guide.Problem("未连接","指定地址离线或暂时不可用。",guide.CONNECT)
            routes=[r for r in routes if set(selected).intersection(r.aliases)]
            if len(routes)!=len(selected):
                raise RuntimeError("重复选择同一实例，请只保留一个地址。")
        return states,routes,blocked

    def _revalidate(self,targets):
        if not any(instances.endpoint(d.serial) is not None for d in targets):
            return
        _,routes,_=self._routes([d.serial for d in targets])
        if any(not any(d.serial in r.aliases and d.binding==r.binding for r in routes) for d in targets):
            raise RuntimeError("实例进程或地址归属已变化，停止。请重新检测。")

    def discover(self) -> None:
        self.devices.clear()
        adb = self.adb
        if self.args.launch:
            self._launch_instances()

        # 各家模拟器的 adb 端口不一样：先并行探一下哪些在监听，再逐个握手
        selected = self.args.serial
        hints = ADB_PORT_HINTS if not selected else [
            int(s.split(":")[1]) for s in selected if re.fullmatch(r"127\.0\.0\.1:\d{1,5}", s)
            and int(s.split(":")[1]) in ADB_PORT_HINTS]
        if self.passive or os.environ.get("FGO_ADB_CONNECTED_ONLY")=="1":
            hints=[]
        self.refused=False
        for port in open_ports(hints) if hints else ():
            self.refused=adb.connect(port) or self.refused
        time.sleep(0.8)
        states,routes,blocked=self._routes(selected)
        for route in routes:
            serial=next((s for s in selected or () if s in route.aliases),route.serial)
            device=Device(serial,connection=states[serial],binding=route.binding,
                          number=route.number,aliases=route.aliases,skipped=len(blocked))
            if device.connection=="device":
                try:
                    self._identify(device)
                except guide.Problem as exc:
                    device.issue=exc.details[1]
                except Exception:
                    device.issue="设备信息读取失败"
            self.devices.append(device)
        if blocked:
            print("[i] 已排除 %d 个共享或归属不明的地址，不作启动目标。" % len(blocked))
            if not self.devices:
                self.devices.append(Device("",issue="无法核实独立的本机实例，请核对多开管理器和 ADB 连接。",skipped=len(blocked)))
        if not self.devices:
            print("[!] "+("本机端口拒绝了调试连接，归属未确认。" if self.refused else "客户端可用，未发现设备，原因未确认。")+guide.CONNECT)
        print("[发现] 在线 %d 台，排除 %d 个地址，%s" % (
            sum(d.counted for d in self.devices),len(blocked)," / ".join(
                "%s %s (%d)" % (d.instance,d.connection,len(d.aliases))
                for d in self.devices if d.serial)),flush=True)

        override = self._parse_map(self.args.map)
        for device in self.devices:
            keys={override[s] for s in device.aliases if s in override}
            if len(keys)>1:
                raise RuntimeError("同一实例的渠道映射冲突。")
            if device.connection!="device" or device.issue:
                continue
            only=(self.args.only or "").split(",")
            matches=[x for x in device.choices if x[0] in (keys or only)]
            picked=self.picked_apps.get(device.serial)
            if picked and len(matches)>1:
                matches=[x for x in matches if x[2]==picked.pkg]
            if len(matches)==1:
                device.select_game(matches[0])
            elif (keys or (len(matches)>1 and len({x[0] for x in matches})==1)) and len(device.choices)>1:
                raise RuntimeError("请指定该实例中唯一的已安装渠道。")
            elif keys:
                key = next(iter(keys))
                display = display_for(key)
                device.key, device.display = key, display
                if not device.pkg:
                    device.pkg = next((n for k, _, names in PACKAGE_RULES if k == key
                                       for n in names), "")
    def _identify(self, device):
        props = self._checked(device, "shell",
            "getprop ro.product.model; getprop ro.build.version.release; "
            "getprop ro.build.version.sdk; getprop ro.product.brand; "
            "getprop ro.product.manufacturer; getprop ro.hardware")
        lines = props.splitlines()
        if len(lines) == 6:
            device.model, device.android = lines[:2]
            if re.fullmatch(r"[1-9][0-9]{0,2}", lines[2]):
                device.sdk = int(lines[2])
        pkgs = self._checked(device,"shell","pm list packages")
        device.packages = sorted({p.split(":", 1)[1] for p in pkgs.splitlines() if p.startswith("package:")})
        device.emulator = emulator_hint(props, device.packages)
        owner = "MuMu" if device.number else listener_hint(device.serial)
        if owner != "未知":
            device.emulator = owner if device.emulator in ("未知", owner) else "冲突"
        try:
            uid=self._checked(device,"shell","id -u").strip()
        except guide.Problem as exc:
            if exc.details[0] in ("连接中断","等待授权"):
                raise
            uid=""
        if not device.packages:
            raise RuntimeError("设备信息不完整")
        device.root=uid=="0"
        self._classify(device)
        choices={}
        for pkg in device.packages:
            if not any(t in pkg for t in ("fgo","fate","fateg","fgetw")):
                continue
            one=Device(device.serial,packages=[pkg])
            self._classify(one)
            if one.key and one.key!="unknown":
                choice_id=(one.key,pkg) if one.display in (names.CHANNEL,names.OTHER) else one.key
                choices.setdefault(choice_id,(one.key,one.display,pkg))
        if device.key in choices:
            choices[device.key]=(device.key,device.display,device.pkg)
        device.choices=list(choices.values())

    def _classify(self, device: Device) -> None:
        # 1) 已知包名
        for key, display, package_names in PACKAGE_RULES:
            for name in package_names:
                if name in device.packages:
                    device.key, device.display, device.pkg = key, display, name
                    return
        # 2) 简中服渠道包：com.bilibili.fgo.<渠道后缀>
        for pkg in device.packages:
            if pkg.startswith("com.bilibili.fgo."):
                suffix = pkg.rsplit(".", 1)[-1].lower()
                display = CN_CHANNELS.get(suffix)
                if display:
                    device.key = suffix
                    device.display, device.pkg = display, pkg
                    return
                # 认不出具体渠道，但至少知道是渠道服
                device.key, device.display, device.pkg = "cn_channel", names.CHANNEL, pkg
                return
        # 3) 关键字兜底
        for key, display, token in NAME_RULES:
            for pkg in device.packages:
                if token in pkg and any(t in pkg for t in ("fgo", "fate", "fateg", "fgetw")):
                    device.key, device.display, device.pkg = key, display, pkg
                    return
        # 4) 装了 FGO 但完全认不出（繁中服/美服/未知渠道）：仍然抓，名字叫「未识别FGO」
        for pkg in device.packages:
            if any(t in pkg for t in ("fgo", "fate", "fateg", "fgetw")) and pkg.count(".") >= 2:
                device.key, device.display, device.pkg = "unknown", "未识别FGO", pkg
                return

    def _parse_map(self, spec: Optional[str]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for chunk in (spec or "").split(","):
            chunk = chunk.strip()
            if not chunk or "=" not in chunk:
                continue
            serial, key = chunk.split("=", 1)
            out[serial.strip()] = key.strip()
        return out

    def _launch_instances(self) -> None:
        ldconsole = None
        for base in LDPLAYER_DIRS:
            path = Path(base) / "ldconsole.exe"
            if path.is_file():
                ldconsole = str(path)
                break
        if not ldconsole:
            print("[i] 没找到 ldconsole.exe，跳过自动启动。")
            return
        proc = run([ldconsole, "list2"], timeout=20)
        indexes = []
        for line in proc.stdout.splitlines():
            parts = line.split(",")
            if parts and parts[0].strip().isdigit():
                indexes.append(int(parts[0].strip()))
        for index in indexes:
            run([ldconsole, "launch", "--index", str(index)], timeout=20)
        if indexes:
            print("[i] 已请求启动 %d 个雷电实例，等待起来……" % len(indexes))
            time.sleep(8)

    # ------------------------------------------------------------- 计划
    def assign(self) -> None:
        base = Path(self.args.out) if self.args.out else HERE / "out"
        if not self.args.out:
            base = base / datetime.now().strftime("%Y%m%d-%H%M%S")
        self.run_dir = base

        chosen = [d for d in self.devices if d.key and (not self.args.only or d.key in self.args.only.split(","))
                  and (not self.args.serial or d.serial in self.args.serial)]
        chosen.sort(key=lambda d: ("huawei", "bilibili", "jp").index(d.key) if d.key in ("huawei", "bilibili", "jp") else 9)
        self.devices = chosen
        port = self.args.port_base
        used={}
        for device in chosen:
            # 上一次运行残留的监听会让新引擎 bind 失败，直接跳过被占用的端口
            device.port = free_port(port)
            port = device.port + 1
            index=used.get(device.display,0)+1
            used[device.display]=index
            device.outdir=base/(device.display if index==1 else f"{device.display}_{index:02d}")

    # ------------------------------------------------------------- 打印
    def show_devices(self) -> None:
        if not self.devices:
            print("（没有设备）")
            return
        print("\n%-18s %-10s %-7s %-6s %s" % ("序列号", "机型", "安卓", "root", "识别为"))
        print("-" * 96)
        for device in self.devices:
            print("%-18s %-10s %-7s %-6s %s" % (
                device.serial, device.model[:10], device.android or "?",
                  "已是" if device.root else "未确认", device.client or "未识别"))
            state={"unauthorized":"待授权，请核对本机授权提示","authorizing":"正在等待授权","offline":"离线，请检查模拟器端调试连接"}.get(device.connection,device.connection)
            print("  %s，实际 SDK %s，连接 %s，入口 %d %s" % (device.instance, device.sdk or "未知",
                  state,len(device.aliases),device.issue))
            if len(device.choices)>1:
                print("  可选渠道 "+ "、".join(device.choice_name(t) for t in device.choices))
        print("在线实例 %d 台" % sum(d.counted for d in self.devices))
        unknown = [d for d in self.devices if d.counted and not d.key]
        if unknown:
            print("\n[i] %d 台没识别到 FGO，可用 --map %s=渠道键 手动指定"
                  % (len(unknown), unknown[0].serial))
        print()

    # ------------------------------------------------------------- 证书
    def ensure_ca(self) -> Path:
        CONFDIR.mkdir(parents=True, exist_ok=True)
        cert = CONFDIR / "mitmproxy-ca-cert.pem"
        if cert.exists():
            return cert
        port = free_port(8899)
        proc = subprocess.Popen(
            self.engine_base() + ["-q", "--listen-host", "127.0.0.1",
                                  "--set", "confdir=%s" % CONFDIR, "-p", str(port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,creationflags=NO_WINDOW,
            env=self._env(FGO_OUTDIR=str(HERE / "conf" / "_init"), FGO_LABEL="_init"),
        )
        try:
            for _ in range(80):
                if cert.exists():
                    return cert
                if proc.poll() is not None:
                    break
                time.sleep(0.25)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if not cert.exists():
            print("[!] mitmproxy 没生成根证书，检查 %s" % CONFDIR)
            sys.exit(2)
        return cert

    def cert_hash(self, cert: Path) -> str:
        try:
            from cryptography import x509  # mitmproxy 依赖，装了就有
            parsed = x509.load_pem_x509_certificate(cert.read_bytes())
            digest = hashlib.md5(parsed.subject.public_bytes()).hexdigest()
            return digest[:8]
        except Exception:
            print("[i] 未装 cryptography，使用 mitmproxy 默认证书哈希 c8750f0d")
            return "c8750f0d"

    def _ca_mounted(self, device: Device) -> bool:
        """bind mount 的源路径在 /proc/mounts 里看不到，只能看 mountinfo 的第 4 字段。"""
        proc = self.adb("-s", device.serial, "shell",
                        "grep -c '%s' /proc/self/mountinfo" % CA_DIR_REMOTE.strip("/"), timeout=6)
        count = proc.stdout.strip()
        if (not count.isdigit() or proc.stderr.strip()
                or proc.returncode != (1 if count == "0" else 0)):
            raise RuntimeError("无法确认已有挂载")
        return int(count) > 0

    def install_ca(self, device: Device, cert: Path, cert_hash: str) -> bool:
        remote = "%s/%s.0" % (CA_DIR_REMOTE, cert_hash)
        mounted = self._ca_mounted(device)
        already = bool(mounted)
        seeded = self.adb.shell(device.serial, "ls %s/.seeded 2>/dev/null" % CA_DIR_REMOTE).strip()
        # 只在「还没挂载、也没播过种」时复制一次原厂证书，避免把挂载点复制进它自己
        if not already and not seeded:
            self.adb.shell(
                device.serial,
                "mkdir -p %s && cp -a /system/etc/security/cacerts/. %s/ && touch %s/.seeded"
                % (CA_DIR_REMOTE, CA_DIR_REMOTE, CA_DIR_REMOTE), timeout=60)
        push = self.adb("-s", device.serial, "push", str(cert), remote, timeout=30)
        if push.returncode != 0 and "No such file" in (push.stderr or ""):
            self.adb.shell(device.serial, "mkdir -p %s" % CA_DIR_REMOTE)
            push = self.adb("-s", device.serial, "push", str(cert), remote, timeout=30)
        if push.returncode != 0:
            print("[!] %s 推送证书失败" % device.display)
            return False
        self.adb.shell(device.serial, "chmod 755 %s; chmod 644 %s/*" % (CA_DIR_REMOTE, CA_DIR_REMOTE))
        self.adb.shell(device.serial,
                       "chcon u:object_r:system_security_cacerts_file:s0 %s 2>/dev/null; true" % remote)
        if not already:
            self.adb.shell(device.serial,
                           "mount -o bind %s /system/etc/security/cacerts" % CA_DIR_REMOTE)
        check = self.adb.shell(device.serial,
                               "ls /system/etc/security/cacerts/%s.0 2>/dev/null" % cert_hash).strip()
        return check == "/system/etc/security/cacerts/%s.0" % cert_hash

    # ------------------------------------------------------------- 代理
    def _ca_identity(self, d):
        """Validate only this runtime's existing CA pair. Never generate it here."""
        from datetime import timezone
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        cert = CONFDIR / "mitmproxy-ca-cert.pem"
        pair = CONFDIR / "mitmproxy-ca.pem"
        if not cert.is_file():
            raise RuntimeError("CA_MISSING 当前运行目录 conf 缺少公开 CA，未生成、未安装。")
        try:
            ca, = x509.load_pem_x509_certificates(cert.read_bytes())
            if not ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                raise ValueError()
            if not ca.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign:
                raise ValueError()
            fp = ca.fingerprint(hashes.SHA256())
        except Exception:
            raise RuntimeError("CA_INVALID 无法确认有效的签发 CA。") from None
        print("[i] CA SHA256", fp.hex(), "UTC", ca.not_valid_before_utc, ca.not_valid_after_utc)
        stamp = self._checked(d,"shell","date +%s").strip()
        if not re.fullmatch("[0-9]{9,11}", stamp) or not all(
                ca.not_valid_before_utc <= t < ca.not_valid_after_utc for t in
                (datetime.now(timezone.utc), datetime.fromtimestamp(int(stamp), timezone.utc))):
            raise RuntimeError("CA_TIME 请核对电脑和实例时间及 CA 有效期。")
        if not pair.is_file():
            raise RuntimeError("CA_PAIR_MISSING 当前运行目录缺少配套的引擎配置。")
        try:
            raw = pair.read_bytes()
            engine_ca = x509.load_pem_x509_certificates(raw)[0]
            key = serialization.load_pem_private_key(raw, password=None)
            if engine_ca.fingerprint(hashes.SHA256()) != fp or key.public_key() != ca.public_key():
                raise ValueError()
        except Exception:
            raise RuntimeError("CA_PAIR_INVALID 公开 CA 和本地引擎配置不匹配或无法读取。") from None
        # Android's subject_hash_old file index uses the first four bytes LE.
        # Only the full DER SHA-256 below is used for certificate identity.
        slot = hashlib.md5(ca.subject.public_bytes(), usedforsecurity=False).digest()[:4][::-1].hex()
        return slot, fp

    def _check_platform(self, d):
        d.existing_trust = False
        if d.sdk < MIN_REVERSE_SDK:
            raise RuntimeError("实际 SDK 未知或不支持反向映射，未切换代理")
        # A modern Conscrypt store may take precedence over the legacy directory.
        # Only accept a pre-existing byte match. Do not install or change trust here.
        store = "/apex/com.android.conscrypt/cacerts"
        probe = self._checked(d, "shell",
            "if [ -d %s ]; then echo apex; else echo legacy; fi" % store).strip()
        if probe == "legacy" and d.sdk < 34:
            return
        if probe != "apex":
            raise RuntimeError("CA_STORE 未确认 Conscrypt 系统证书目录，已停止。")
        slot, fp = self._ca_identity(d)
        # Only read indexed public roots. Check contiguous suffixes starting at .0.
        reply = self._checked(d, "shell",
            "i=0; while true; do f=%s/%s.$i; "
            '[ -f "$f" ] || break; cat "$f" || exit 1; echo; echo END_SLOT; i=$((i+1)); done' % (store, slot))
        import ssl
        anchors = [m.group() for entry in reply.split("\nEND_SLOT\n")
                   if (m := re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", entry, re.S))]
        try:
            matched = any(hashlib.sha256(ssl.PEM_cert_to_DER_cert(p)).digest() == fp for p in anchors)
        except Exception:
            raise RuntimeError("CA_STORE 系统公开证书无法解析。") from None
        if not matched:
            raise RuntimeError("CA_NOT_FOUND 未在 Conscrypt 对应位置确认同一公开根，已停止。用户证书不能证明应用信任。")
        d.existing_trust = True
        print("[i] SDK %d 系统目录公开证书匹配，启用状态和应用信任仍未验证" % d.sdk)

    def _checked(self, d, *args):
        proc = self.adb("-s", d.serial, *args, timeout=6)
        # Never log settings, probe replies or adb stderr.
        if proc.returncode or proc.stderr.strip():
            raise guide.adb_problem(proc)
        return proc.stdout

    def _setting(self, d, key):
        lines = self._checked(d, "shell", "settings get global " + key).splitlines()
        if len(lines) != 1:
            raise RuntimeError("代理配置无法确认")
        return lines[0]

    _PROXY_KEYS = ("global_http_proxy_host", "global_http_proxy_port",
                   "global_http_proxy_exclusion_list", "global_proxy_pac_url", "http_proxy")

    def _proxy_fields(self,d):
        return tuple(self._setting(d, key) for key in self._PROXY_KEYS)

    def _proxy_state(self, d, fields=None):
        # AOSP also stores the effective global proxy in separate fields.
        host, port, excl, pac, raw = fields if fields is not None else self._proxy_fields(d)
        empty = ("", "null")
        if excl in empty and pac in empty:
            if host in empty and port in (*empty, "0"):
                return raw, "none"
            if host == "127.0.0.1" and port == str(d.port):
                return raw, "ours"
        return raw, "other"

    def _idle_proxy(self, d):
        raw, split = self._proxy_state(d)
        if raw not in ("null", "", ":0") or split != "none":
            raise RuntimeError("已有代理、PAC 或配置不明，保留原设置并停止")
        return raw

    def _route(self, d):
        src = "tcp:%d" % d.port
        rows = self._checked(d, "reverse", "--list").splitlines()
        return [p[-1] for p in map(str.split, rows) if len(p) >= 2 and p[-2] == src]

    def _listening(self, d):
        # A frozen engine owns its socket directly. A venv launcher can spawn Python.
        exe = Path(os.environ["SystemRoot"]) / "System32" / "netstat.exe"
        proc = run([str(exe), "-ano", "-p", "tcp"], timeout=3)
        if proc.returncode:
            raise RuntimeError("无法确认本机监听")
        addr = "127.0.0.1:%d" % d.port
        return any(len(p) == 5 and p[:3] == ["TCP", addr, "0.0.0.0:0"]
                   and (not FROZEN or p[4] == str(d.engine.pid))
                   for p in map(str.split, proc.stdout.splitlines()))

    def _prepare_route(self, d):
        for _ in range(40):
            if d.engine.poll() is not None:
                raise RuntimeError("引擎启动失败")
            if self._listening(d):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("引擎监听超时或端口归属不符")
        src = "tcp:%d" % d.port
        if self._route(d):
            raise RuntimeError("已有反向映射，保留原映射")
        try:
            self._checked(d, "reverse", "--no-rebind", src, src)
        except (Exception, KeyboardInterrupt):
            print("[!] %s 映射建立未确认，未接管该端口" % d.display)
            raise
        self.flags[d.serial]["reverse"] = True
        if self._route(d) != [src]:
            raise RuntimeError("反向映射回读失败")
        # A TCP connect to adbd alone can succeed with no engine behind it.
        # This intentionally incomplete request has no upstream or valid HTTP flow.
        token = os.urandom(16).hex()
        # MuMu SDK 32 reverse drops the reply on immediate stdin EOF.
        reply = self._checked(d, "shell",
            r"(printf 'GET /%s\r\n\r\n'; sleep 1) | toybox nc -w 2 -W 2 127.0.0.1 %d" % (token, d.port))
        if not (reply.startswith("HTTP/1.1 400 ") and "\nServer: mitmproxy " in reply
                and token in reply and d.engine.poll() is None):
            raise RuntimeError("设备到本机引擎的回环检查失败")
        d.proxy_mode = "reverse"

    def setup_proxy(self, device: Device) -> bool:
        state = self.flags[device.serial]
        old = self._proxy_fields(device)
        if self._proxy_state(device, old) != (state["old"], "none"):
            raise RuntimeError("启动期间代理已变化")
        state["fields"] = old
        self._check_route(device)
        proxy = "127.0.0.1:%d" % device.port
        state["proxy"] = proxy  # The write can succeed even when adb times out.
        self._checked(device, "shell", "settings put global http_proxy " + proxy)
        for _ in range(6):
            raw, split = self._proxy_state(device)
            if raw != proxy or split == "other":
                raise RuntimeError("代理回读失败或已发生外部变更")
            if split == "ours":
                self._check_route(device)
                return True
            time.sleep(.2)
        raise RuntimeError("仅旧字段写入，未确认系统代理生效，正在还原")

    def _check_route(self, d):
        if d.engine.poll() is not None or self._route(d) != ["tcp:%d" % d.port]:
            raise RuntimeError("引擎退出或反向映射丢失")

    def _restore_proxy(self, d, state):
        original = state["fields"]
        current = self._proxy_fields(d)
        raw, split = self._proxy_state(d, current)
        if current == original:
            return
        if raw != state["proxy"] or split == "other":
            raise RuntimeError("代理已变化，保留当前值")
        # An empty/deleted legacy setting alone may not notify ProxyTracker to clear.
        self._checked(d, "shell", "settings put global http_proxy :0")
        for _ in range(5):
            raw, split = self._proxy_state(d)
            if raw != ":0" or split == "other":
                raise RuntimeError("还原期间代理已变化")
            if split == "none":
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("全局代理未解除")
        # ProxyTracker clears split fields to empty strings and 0 even when absent
        # originally. Restore only inactive values. Never interpolate device output.
        expected = self._proxy_fields(d)
        if self._proxy_state(d, expected) != (":0", "none"):
            raise RuntimeError("解除代理后配置已变化")
        for i,key in enumerate(self._PROXY_KEYS):
            if expected[i] == original[i]:
                continue
            if self._proxy_fields(d) != expected:
                raise RuntimeError("还原期间检测到第三方变更")
            safe = {"null": "delete global "+key, "": "put global "+key+" ''"}
            if key == "global_http_proxy_port":
                safe["0"] = "put global global_http_proxy_port 0"
            if original[i] not in safe:
                raise RuntimeError("原配置不属于可还原的空值")
            self._checked(d, "shell", "settings "+safe[original[i]])
            expected = expected[:i] + (original[i],) + expected[i+1:]
        if self._proxy_fields(d) != original:
            raise RuntimeError("五项代理设置未完整还原")

    def restore(self, device: Device, unmount_ca: bool = True) -> None:
        state = self.flags.pop(device.serial, {})
        if "proxy" in state:
            try:
                self._restore_proxy(device, state)
            except (Exception, KeyboardInterrupt):
                self.cleanup_failed = True
                self.restore_errors.setdefault(device.serial,[]).append("代理")
                print("[!] %s 代理未确认还原，请核对原配置" % device.display)
        if state.get("reverse"):
            try:
                src = "tcp:%d" % device.port
                route = self._route(device)
                if route == [src]:
                    self._checked(device, "reverse", "--remove", src)
                    if self._route(device):
                        raise RuntimeError()
                elif route:
                    raise RuntimeError()
            except (Exception, KeyboardInterrupt):
                self.cleanup_failed = True
                self.restore_errors.setdefault(device.serial,[]).append("映射")
                print("[!] %s 映射已变化或清理未确认" % device.display)
        if unmount_ca and state.get("ca"):
            try:
                if self._ca_mounted(device):
                    self._checked(device, "shell", "umount /system/etc/security/cacerts")
                if self._ca_mounted(device):
                    raise RuntimeError()
            except (Exception, KeyboardInterrupt):
                self.cleanup_failed = True
                self.restore_errors.setdefault(device.serial,[]).append("临时挂载")
                print("[!] %s 挂载清理未确认" % device.display)
        failed=self.restore_errors.get(device.serial,())
        for checked,name,ok,err in (("proxy" in state,"代理","PROXY","END01"),
                (state.get("reverse"),"映射","ROUTE","END02"),
                (unmount_ca and state.get("ca"),"临时挂载","MOUNT","END03")):
            if checked:
                self.journal.add(err if name in failed else ok,"收尾",device)

    # ------------------------------------------------------------- 引擎
    def stop_game(self, device: Device) -> None:
        """先杀掉还在跑的 FGO 进程。

        游戏进程在启动时就把「系统证书列表」读进内存了；抓包前如果它已经在跑，
        它不认我们新装的证书，所有请求都会 TLS 失败（画面表现为连接断开/登录失败）。
        """
        if not device.pkg or self.args.no_kill:
            return
        pid = self.adb.shell(device.serial, "pidof %s" % device.pkg, timeout=10).strip()
        if not pid:
            return
        if not re.fullmatch(r"\d+(?:\s+\d+)*",pid):
            raise guide.Problem("进程未确认","无法读取游戏进程状态。",guide.CONNECT)
        self._checked(device,"shell", "am force-stop %s" % device.pkg)
        print("    %s 发现游戏还在运行（pid %s），已结束旧进程——请重新打开游戏"
              % (device.display, pid.split()[0]))

    def _env(self, **extra) -> dict:
        env = os.environ.copy()
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def start_engine(self, device: Device) -> None:
        device.outdir.mkdir(parents=True, exist_ok=True)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        log = (self.run_dir / "_engines.log").open("a", encoding="utf-8")
        env = self._env(
            FGO_OUTDIR=str(device.outdir), FGO_LABEL=device.key,
            FGO_DISPLAY=device.display, FGO_DEVICE=device.serial,
            FGO_PKG=device.pkg, FGO_PORT=device.port,
            FGO_DUMP_FLOW="1" if self.args.flow_dump else "0",
        )
        cmd = self.engine_base() + ["-q", "--listen-host", "127.0.0.1",
               "--set", "confdir=%s" % CONFDIR,
               # 账号全量数据响应很大（简中服 ac.php 10MB、日服 login/top 5.6MB）。
               # 注意 0 在 mitmproxy 里等于「全都 stream」，那样插件拿不到 body，
               # 所以这里给一个远大于账号数据、又不会把资源 CDN 拖进来的阈值
               # （资源 CDN 已经在 ignore_hosts 里，根本不经过解密）。
               "--set", "stream_large_bodies=64m",
               "--set", "body_size_limit=256m",
               "--set", "flow_detail=0",
               "-p", str(device.port),
               "-s", str(ADDON)]
        with log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log, env=env,creationflags=NO_WINDOW)
        device.engine = proc
        self.procs.append(proc)
        print("[+] %s 引擎已启动：%s -> %s" % (device.display, device.serial, device.outdir))

    def network_test(self):
        """Explicit loopback device. This diagnostic never switches the system proxy."""
        import signal
        import tempfile
        selected = self.args.serial or []
        if (len(selected) != 1 or not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}|emulator-[0-9]{1,5}", selected[0])
                or self.args.launch or self.args.clean or self.args.start or self.args.list or self.args.dry_run
                or not 1024 <= self.args.port_base <= 65535 or not 0 <= self.args.duration <= 60):
            print("测试必须明确指定单个本机实例及有效端口，不能混用其他模式")
            return 2
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, signal.default_int_handler)
        self.adb = self._adb()
        _,routes,_=self._routes(selected)
        d = Device(serial=selected[0], port=self.args.port_base, display="HTTP test",binding=routes[0].binding)
        self.devices = [d]
        old = self._idle_proxy(d)
        if self._route(d):
            raise RuntimeError("测试端口已有映射")
        self.flags[d.serial] = {"old": old}
        token = os.urandom(16).hex()
        rc = 0
        with tempfile.TemporaryDirectory(prefix="probe-", dir=HERE) as tmp:
            cmd = self.engine_base() + ["-q", "--listen-host", "127.0.0.1", "-p", str(d.port),
                "--set", "confdir=" + tmp, "--set", "connection_strategy=lazy",
                "--set", "flow_detail=0", "-s", str(RES_DIR / "probe_addon.py")]
            try:
                d.engine = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env=self._env(FGO_TEST_TOKEN=token, FGO_TEST_WEB=int(self.args.test_web)))
                self.procs.append(d.engine)
                self._prepare_route(d)
                print("PROBE route ready", flush=True)
                reply = self._checked(d, "shell",
                    r"(printf 'GET http://fgocapture.invalid/%s HTTP/1.1\r\nHost: fgocapture.invalid\r\nConnection: close\r\n\r\n'; sleep 1) | toybox nc -w 2 -W 3 127.0.0.1 %d" % (token, d.port))
                if not (reply.startswith("HTTP/1.1 204 ") and "X-Probe: " + token in reply):
                    raise RuntimeError("测试响应不匹配")
                print("PROBE captured synthetic HTTP 204", flush=True)
                if self.args.test_web:
                    cmd = (r"(printf 'HEAD http://www.msftconnecttest.com/connecttest.txt HTTP/1.1\r\n"
                           r"Host: www.msftconnecttest.com\r\nX-Test: %s\r\nConnection: close\r\n\r\n'; "
                           r"sleep 3) | toybox nc -w 2 -W 4 127.0.0.1 %d" % (token, d.port))
                    web = self._checked(d, "shell", cmd)
                    if not (web.startswith("HTTP/1.1 200 ") and "X-Probe: "+token in web):
                        raise RuntimeError("受控联网检查未收到匹配的 HTTP 200")
                    print("PROBE forwarded HTTP HEAD 200", flush=True)
                for _ in range(self.args.duration):
                    self._check_route(d)
                    time.sleep(1)
            except KeyboardInterrupt:
                print("PROBE interrupted", flush=True)
                rc = 130
            finally:
                self.shutdown(False)
        return 1 if self.cleanup_failed else rc

    # ------------------------------------------------------------- 状态
    def _prepare_output(self,targets):
        self.step(None,"输出检查")
        guide.reserve(self.run_dir)
        guide.reserve(self.run_dir/"导入文件")
        for d in targets:
            self.step(d,"输出检查")
            if Path(d.display).name!=d.display or d.display in ("",".",".."):
                raise guide.Problem("路径异常","输出名称无效。","请核对渠道映射后重试。")
            guide.reserve(d.outdir)
            self.guarded_output.add(d.serial)

    def all_exported(self):
        return bool(self.devices) and all(d.serial in self.exported for d in self.devices)

    def monitor_once(self):
        lines=[]
        for d in self.devices:
            if d.serial in self.exported or d.serial in self.file_errors:
                continue
            region=guide.status(d.outdir)[1] if d.serial in self.guarded_output else ""
            if region and region!=d.observed_region:
                d.observed_region=region
                lines.append(d.instance+" "+d.visible+" 正在等待目标文件")
                if self.send:
                    self.send(("region",d.serial,d.visible))
            if self.began is not None and time.monotonic()-self.began>=60:
                self.note(d,"仍在等待","已等待至少 60 秒，尚未确认目标文件。",
                          "核对实例和渠道，确认游戏已进入公告页。可继续等，或停止并检查网络。")
                lines.append(d.visible+" 仍在等待目标文件")
        return lines

    # ------------------------------------------------------------- 引擎配置
    def write_engine_config(self) -> None:
        """把「不解密的域名」写进 confdir/config.yaml。

        注意：命令行 `--set ignore_hosts=a,b,c` 只会被当成**一个**正则字符串
        （实测 mitmproxy 12 不按逗号拆分），所以必须走配置文件写成 YAML 列表。
        """
        CONFDIR.mkdir(parents=True, exist_ok=True)
        config = {"ignore_hosts": self.ignore_patterns}
        (CONFDIR / "config.yaml").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # ------------------------------------------------------------- 导出
    def _label_for(self,device):
        # Allocate only against this run's own successful exports. An existing
        # unrelated file still goes through the original no-overwrite guard.
        label=device.visible
        used={item[0] for item in self.records.values()}
        if label not in used:
            return label
        n=2
        while f"{label}_{n:02d}" in used:
            n+=1
        return f"{label}_{n:02d}"

    def export_ready(self):
        newly=[]
        for d in self.devices:
            if d.serial in self.exported or d.serial not in self.guarded_output:
                continue
            try:
                files=sorted((p for p in (d.outdir/"chaldea").glob("toplogin_*.json")
                             if not p.name.endswith(".decoded.json") and not p.is_symlink()),
                             key=lambda p:p.stat().st_size,reverse=True)
                if not files:
                    if guide.status(d.outdir)[0]:
                        raise guide.Problem("文件待核验","已收到生成标记，尚未找到原始文件。","等待写入完成，若持续无文件请检查磁盘和目录权限。")
                    continue
                for source in files:
                    region=guide.status(d.outdir,source.name)[1]
                    previous=d.observed_region
                    d.observed_region=region or None
                    label=self._label_for(d)
                    dest=self.run_dir/"导入文件"/(label+"_toplogin.json")
                    try:
                        checksum,size=guide.publish(source,dest)
                    except guide.Problem as problem:
                        d.observed_region=previous
                        if problem.details[0]!="文件待核验" or source==files[-1]:
                            raise
                        continue
                    break
                self.records[d.serial]=(label,dest,checksum,d.observed_region or "")
                self.exported.add(d.serial)
                self.file_errors.pop(d.serial,None)
                newly.append((d.visible,dest,size))
                self.note(d,"已生成","本次文件已写入，等待其余实例或收尾。","请勿外传文件。")
            except (OSError,guide.Problem) as exc:
                detail=guide.explain(exc,"保存文件")
                if self.file_errors.get(d.serial)!=detail:
                    self.file_errors[d.serial]=detail
                    self.note(d,*detail)
        if newly:
            self._write_exports_readme()
        return newly

    def _exported_entries(self):
        entries=[]
        for i,d in enumerate(self.devices,1):
            if d.serial in self.exported:
                _,dest,_,region=self.records[d.serial]
                label=names.caption(region) or "区服待确认"
                instance=d.instance if d.number else f"实例 {i}"
                entries.append((f"{instance} · {label}",dest))
        return entries

    def verify_outputs(self):
        for d in self.devices:
            if d.serial not in self.records:
                continue
            _,dest,expected,_=self.records[d.serial]
            try:
                valid=guide.digest(dest)==expected
            except OSError:
                valid=False
            if valid:
                self.verified.add(d.serial)
            else:
                self.verified.discard(d.serial)
                self.exported.discard(d.serial)
                self.file_errors[d.serial]=("文件已变化","收尾时无法确认导出文件完整。","保留明细，勿导入此文件。核对目录权限后重新检测。")
                self.note(d,*self.file_errors[d.serial])

    def _write_exports_readme(self) -> None:
        exports = self.run_dir / "导入文件"
        entries = self._exported_entries()
        if not entries:
            return
        lines = ["Chaldea 导入文件（原样导入，勿改内容）", ""]
        for label, dest in entries:
            lines.append("%s -> %s（%.1f MB）" % (label, dest.name, dest.stat().st_size / 1024 / 1024))
        lines += ["", "在 Chaldea 的导入功能中选择 HTTPS 抓包，核对账号和区服后选择本次原始文件。",
                  "导入前请按结果页核对实例、区服和目标账号。文件名中的序号仅用于避免重名。", ""]
        try:
            (exports / "README.txt").write_text("\n".join(lines), encoding="utf-8")
        except Exception:
            pass

    def export_chaldea(self) -> List[tuple]:
        """收尾时再扫一遍（幂等），返回所有已导出的文件。"""
        self.export_ready()
        self.verify_outputs()
        self._write_exports_readme()
        return self._exported_entries()

    def write_run_readme(self) -> None:
        run_dir = getattr(self, "run_dir", None)
        if run_dir is None:
            return
        run_dir.mkdir(parents=True, exist_ok=True)
        lines = [
            "FGO 抓包 —— %s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "",
            "目录对应关系：",
        ]
        for i,device in enumerate(self.devices,1):
            instance=device.instance if device.number else f"实例 {i}"
            lines.append("  %-12s <- %s  %s" % (device.outdir.name, instance, device.serial))
        lines += [
            "",
            "本次导入文件（导入前请核对目标账号）：",
        ]
        entries = self._exported_entries()
        if entries:
            for label, dest in entries:
                lines.append("  %-22s -> 导入文件\\%s" % (label, dest.name))
        else:
            lines.append("  （一个都没抓到，看下方目录里的 errors.log / index.csv）")
        lines += [
            "",
            "抓成功的服，明细目录（game/ flows/ index.csv 等）会在退出时删掉，只留「导入文件/」；",
            "没抓成功的服整份保留，方便重试排查。想全部保留就加 --keep-all。",
            "",
        ]
        (run_dir / "README.txt").write_text("\n".join(lines), encoding="utf-8")

    def shutdown(self, started=True) -> None:
        self.journal.add("CLEAN","收尾")
        print("\n[i] 收尾：核对本次变更，停止引擎")
        if self.send:
            self.send(("cleanup","正在恢复配置并核对文件，请稍候。"))
        for device in self.devices:
            if device.serial in self.flags:
                self.restore(device, unmount_ca=not self.args.keep_ca)
        for proc in self.procs:
            try:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired, KeyboardInterrupt):
                self.cleanup_failed = True
                self.engine_uncertain=True
                self.journal.add("END04","收尾")
                print("[!] 引擎退出未确认")
        if not started:
            return
        found = self.export_chaldea()
        self.write_run_readme()
        if found:
            print("\n[★] Chaldea 导入文件：")
            for display, dest in found:
                print("    %-10s %s" % (display, dest))
        else:
            print("\n[!] 本次没有确认完整的导入文件。请核对渠道、目录空间和连接状态。")

        if not self.args.keep_all:
            self.cleanup_run()
        if self.file_errors:
            self.cleanup_failed=True

    def cleanup_run(self) -> None:
        """只留导入文件：把本次导出了的服目录整个删掉（flows/game/index/auth…全不要）。

        没抓到导入文件的服保留全部，方便排查。
        """
        removed = 0
        for device in self.devices:
            outdir = getattr(device, "outdir", None)
            if not outdir or not outdir.exists():
                continue
            if device.serial not in self.exported:
                continue
            try:
                shutil.rmtree(outdir)
                removed += 1
            except Exception:
                pass
        try:
            (self.run_dir / "_engines.log").unlink()
        except Exception:
            pass
        if removed:
            print("\n[i] 已删除 %d 个实例的中间明细。导入文件及其余明细请勿外传。" % removed)
            print("    下次想保留明细排查，加 --keep-all")

    # ------------------------------------------------------------- 入口
    def assess(self, d):
        """One read-only gate shared by the window and final launch check."""
        def block(status,reason,step):
            return Assessment(d,status,reason,step)

        retry="等实例启动完成后重新检测，或改选其他可用实例。"
        if d.connection in ("unauthorized","authorizing"):
            return block("等待授权","ADB 尚未获得这台实例的授权。","核实连接的是自己的电脑和实例，再处理授权提示并重新检测。")
        if d.connection!="device":
            return block("未连接","ADB 连接已离线。","检查模拟器是否运行，恢复原有的本机 ADB 连接后重新检测。")
        if d.issue or not d.sdk or d.emulator=="冲突":
            return block("无法判断",d.issue or ("实例身份不一致" if d.emulator=="冲突" else "未能读取系统 SDK 版本"),retry)
        if d.sdk<MIN_REVERSE_SDK:
            return block("系统不支持",f"SDK 低于 {MIN_REVERSE_SDK}，无法使用所需的反向端口映射。","请选择已通过检测的实例。仅更换 Android 版本不能保证可用。")
        if not d.key or d.key=="unknown":
            return block("未识别游戏","未找到能识别的 FGO 客户端。","核对游戏所在实例和渠道，再重新检测。")
        try:
            old=self._idle_proxy(d)
        except guide.Problem as exc:
            return block(*exc.details)
        except RuntimeError as exc:
            if "已有代理" in str(exc):
                return block("配置冲突","检测到已有代理或自动配置，已保留原设置。","不要清除原代理。请选用其他空闲实例。")
            return block("无法判断","无法读取代理设置。",retry)
        try:
            self._check_platform(d)
        except guide.Problem as exc:
            return block(*exc.details)
        except RuntimeError as exc:
            code=str(exc).split(" ",1)[0]
            reason={
                "CA_MISSING":"工具缺少公开证书。",
                "CA_INVALID":"工具证书不能用于签发。",
                "CA_TIME":"证书有效期或系统时间异常。",
                "CA_PAIR_MISSING":"工具缺少配套的证书配置。",
                "CA_PAIR_INVALID":"工具的证书配置不匹配。",
                "CA_STORE":"无法确认系统证书来源。",
                "CA_NOT_FOUND":"系统中未确认匹配的可信证书。",
            }.get(code)
            if not reason:
                return block("无法判断","暂时无法检查系统信任条件。",retry)
            step="核对电脑和实例的时间后重新检测。" if code=="CA_TIME" else "请改选可用实例，无需降级或改证书。"
            return block("证书条件不足",reason+" 即使能正常联网，当前也无法抓取游戏数据。",step)
        except Exception:
            return block("无法判断","证书检查未完成。",retry)
        try:
            if self._route(d):
                return block("端口占用","所需的反向映射已被占用。","保留现有映射，等待原任务结束后重新检测。")
            if "nc" not in self._checked(d,"shell","toybox").split():
                return block("缺少组件","未检测到网络自检组件 nc。","选择具备网络自检能力的实例。")
            if not d.existing_trust and self._ca_mounted(d):
                return block("配置冲突","检测到已有的证书挂载。","请先核对之前的任务是否已收尾，不要自行清除。")
        except guide.Problem as exc:
            return block(*exc.details)
        except (RuntimeError,OSError):
            return block("无法判断","未能核实映射或网络自检能力。",retry)
        d.previous_proxy=old
        if d.existing_trust:
            return Assessment(d,"可继续","已有证书配置匹配，此路径无需 Root。","实际游戏信任情况以运行结果为准。",True)
        if d.root:
            return Assessment(d,"可继续","该路径需要 Root，当前 ADB 已具备 Root。","启动将使用原有临时挂载流程，请先保存游戏进度。",True)
        return Assessment(d,"可继续","该路径需要 ADB Root，启动时确认权限。",
                          "点击开始后按原流程检查权限及临时挂载条件。",True)

    def scan(self,connect=False):
        self.journal.add("SCAN","检测")
        rows=self._scan(connect)
        self.journal.scan(rows)
        return rows

    def _scan(self,connect=False):
        self.passive=not connect
        self.devices.clear()
        try:
            self.adb=self._adb()
            self.discover()
        except guide.Problem as exc:
            return [Assessment(Device(""),*exc.details)]
        except (SystemExit,Exception) as exc:
            reason="没有找到 ADB 程序。" if isinstance(exc,SystemExit) else "ADB 服务没有正常响应。"
            return [Assessment(Device(""),"无法连接",reason,"确认安装包完整，检查本机 ADB 服务后重新检测。")]
        if not self.devices:
            if self.refused:
                return [Assessment(Device(""),"连接未建立","探测到的本机端口拒绝了连接，未确认是哪台实例。",guide.CONNECT)]
            return [Assessment(Device(""),"未连接","电脑端 ADB 可用，暂未发现设备，原因未确认。",guide.CONNECT)]
        result=[]
        port=self.args.port_base
        for d in self.devices:
            try:
                d.port=free_port(port)
                row=self.assess(d)
                if row.ready:
                    port=d.port+1
                result.append(row)
            except RuntimeError as exc:
                result.append(Assessment(d,*guide.explain(exc,"启动复查")))
            except Exception:
                result.append(Assessment(d,"无法判断","检查未能完成。","检查端口和实例状态后重新检测。"))
        return result

    def step(self,d,phase):
        self.current,self.phase=d,phase
        self.journal.add("STEP",phase,d)
        if self.cancel and self.cancel.is_set():
            raise KeyboardInterrupt
        if self.send and d:
            self.note(d,phase,"正在"+phase+"。","完成后自动进入下一步。")
        elif self.send:
            self.send(("phase","正在"+phase+"，请稍候。"))

    def note(self,d,status,reason,action):
        if status!=self.phase:
            self.journal.status(status,"保存文件" if status not in ("等待数据","仍在等待") else self.phase,d)
        if self.send:
            self.send(("row",d.serial,status,reason,action,"",d.visible))
        print("[i] %s %s · %s · %s %s %s" % (d.instance,d.visible,self.phase,status,reason,action))

    def desktop(self,picked,send,cancel):
        session=Capture(copy.copy(self.args))
        session.journal=self.journal
        session.passive=True
        session.send,session.cancel=send,cancel
        return session.execute(picked)

    def run(self):
        picked=None
        if len(sys.argv)==1:
            from compat_ui import choose
            picked=choose(self.scan,CANDIDATE)
            if not picked:
                print("已退出检测。")
                return 0
        return self.execute(picked)

    def execute(self,picked):
        failure=None
        self.journal.add("START","启动复查")
        rc=1
        try:
            rc=self._session(picked)
        except KeyboardInterrupt:
            if not self.cancel or not self.cancel.is_set():
                self.journal.add("STOP",self.phase,self.current)
            rc=130
        except (Exception,SystemExit) as exc:
            failure=guide.explain(exc,self.phase)
            if not self.reported_failure:
                self.journal.status(failure[0],self.phase,self.current)
            code=str(exc).split(" ",1)[0]
            prefix=code if re.fullmatch("CA_[A-Z_]+",code) else ""
            who=self.current.instance+" "+self.current.visible if self.current else "本次任务"
            print("[!]",who,self.phase,prefix,*failure)
            if failure[0]=="客户端缺失":
                rc=2
        if self.send:
            for row in picked:
                d=row.device
                key=d.serial
                failed=self.current is None or self.current.serial==key
                if failure and failed:
                    status,reason,action=failure
                    reason=self.phase+" · "+reason
                elif key in self.file_errors:
                    status,reason,action=self.file_errors[key]
                elif key in self.exported:
                    status,reason,action="已生成","本次导入文件通过格式和复制检查。","请在 Chaldea 中自行导入，尚未验证导入结果。"
                else:
                    status,reason,action="已停止","本次未确认导入文件。",guide.RETRY
                    if failure:
                        reason="同批任务未能完成，本实例未确认导出。"
                    elif not rc and self.started:
                        reason="已结束等待，未收到可确认的文件。"
                if key in self.restore_errors or self.engine_uncertain:
                    detail="、".join(self.restore_errors.get(key,[]))
                    if self.engine_uncertain:
                        detail+=("、" if detail else "")+"引擎退出"
                    reason=detail+"未确认。"+reason
                    status,action="恢复待核对",guide.RESTORE
                path=""
                region=""
                if key in self.exported and key in self.records:
                    _,dest,_,region=self.records[key]
                    path=str(dest.absolute())
                    reason+="  区服："+(names.caption(region) or "待确认，请核对目标账号")
                self.journal.add(("OK" if key in self.verified else "FILE") if path else "NONE","结果",d)
                self.send(("result",key,status,reason,action,path,names.caption(region) or ("区服待确认" if path else "")))
            if not self.touched and not self.restore_errors and not self.engine_uncertain:
                self.journal.add("IDLE","收尾")
            self.journal.add("DONE","结果")
            self.send(("done",rc,bool(self.restore_errors or self.engine_uncertain),self.touched))
        return rc

    def _session(self,picked):
        interactive=picked is not None
        selected={}
        if interactive:
            selected={r.device.serial:r.identity() for r in picked if r.ready}
            if not selected or len(selected)!=len(picked):
                raise RuntimeError("实例选择无效，未启动。")
            self.picked_apps={r.device.serial:r.device for r in picked}
            self.args.serial=list(selected)
            self.args.map=",".join(r.device.serial+"="+r.device.key for r in picked if len(r.device.choices)>1)
            self.devices.clear()
        self.adb = self._adb()
        print("[i] adb: %s" % self.adb.path)

        self.discover()
        self.show_devices()
        if selected and (set(selected)!={d.serial for d in self.devices} or any(d.issue for d in self.devices)):
            raise RuntimeError("所选实例连接已变化，请重新检测。")
        if self.args.list:
            return 0
        if not self.devices:
            return 1
        self.assign()
        targets = [d for d in self.devices if d.key and d.port]
        if self.args.serial and not (self.args.dry_run or self.args.only) and set(self.args.serial)!={d.serial for d in targets}:
            raise RuntimeError("指定的实例未能全部识别，请重新检测。")
        if not targets:
            print("[!] 没有匹配的目标。请核对连接、已安装的游戏和渠道，再运行 --list。")
            return 1

        print("\n抓包计划：")
        for device in targets:
            print("  %-10s %-18s 端口 %d -> %s" % (device.client, device.serial, device.port, device.outdir))
        if self.args.dry_run:
            return 0
        if not interactive and not self.args.check_trust and self.args.serial and not self.args.start:
            print("开始会临时改变目标实例的全局代理，旧系统可能会使用原有证书挂载流程。")
            if not sys.stdin or not sys.stdin.isatty() or input("确认开始请键入 START，回车取消 > ").strip() != "START":
                print("已取消，未更改代理或证书。")
                return 0
        if not FROZEN and not self.args.check_trust:
            print("[i] mitmdump: %s" % self.mitmdump)

        if (len({d.binding or ("serial",d.serial) for d in targets}) != len(targets)
                or len({d.serial for d in targets}) != len(targets)
                or len({d.channel_group for d in targets}) != len(targets)
                or len({d.outdir for d in targets}) != len(targets)):
            raise RuntimeError("目标或输出目录重复")
        for d in targets:
            self.step(d,"启动复查")
            if d.emulator == "冲突":
                raise RuntimeError("目标实例品牌线索冲突，停止")
            if self.args.check_trust:
                self.flags[d.serial] = {"old": self._idle_proxy(d)}
                self._check_platform(d)
                continue
            check=self.assess(d)
            if not check.ready:
                raise guide.Problem(check.status,check.reason,check.next_step)
            if selected and selected.get(d.serial)!=check.identity():
                raise RuntimeError("实例或系统已变化，未启动。请重新检测。")
            self.flags[d.serial]={"old":d.previous_proxy}
        if self.args.check_trust:
            if not all(d.existing_trust for d in targets):
                print("[!] 旧系统路径无法只读确认已有信任，未做任何安装。")
                return 1
            print("[i] 仅完成配置检查，未运行抓包。")
            return 0
        self.step(None,"启动复查")
        self._revalidate(targets)
        self._prepare_output(targets)
        for d in targets:
            if not d.existing_trust:
                self.step(d,"权限确认")
                if not self.adb.root(d.serial):
                    raise guide.Problem("Root 未确认","当前 ADB 权限不足。",guide.ROOT)
                if self._ca_mounted(d):
                    raise guide.Problem("配置冲突","已存在挂载，未继续。","请核对前次任务的收尾结果。")
        if any(not d.existing_trust and not d.root for d in targets):
            self._revalidate(targets)

        self.step(None,"证书检查")
        self.started = False
        try:
            self._capture(targets)
        except KeyboardInterrupt:
            if not self.cancel or not self.cancel.is_set():
                self.journal.add("STOP",self.phase,self.current)
            print("\n[i] 收到 Ctrl+C")
            return 130
        except (Exception,SystemExit) as exc:
            self.journal.status(guide.explain(exc,self.phase)[0],self.phase,self.current)
            self.reported_failure=True
            raise
        finally:
            self.touched=any(any(k in state for k in ("reverse","proxy","ca")) for state in self.flags.values())
            try:
                self.shutdown(self.started)
            except (Exception,SystemExit,KeyboardInterrupt):
                self.journal.add("END05","收尾")
                self.engine_uncertain=True
                self.reported_failure=False
                self.phase="收尾"
                self.current=None
                raise
        if self.cleanup_failed:
            return 1
        print("\n[i] 完成。结果在：%s" % self.run_dir)
        for device in self.devices:
            summary = device.outdir / "summary.md"
            if summary.exists():
                print("    %s -> %s" % (device.display, summary))
        return 0

    def _capture(self, targets):
        cert = (CONFDIR / "mitmproxy-ca-cert.pem" if any(d.existing_trust for d in targets)
                else self.ensure_ca())
        self.write_engine_config()
        cert_hash = self.cert_hash(cert) if any(not d.existing_trust for d in targets) else None

        for device in targets:
            self.step(device,"证书检查")
            if not device.existing_trust:
                self.flags[device.serial]["ca"] = True
                if not self.install_ca(device, cert, cert_hash):
                    raise RuntimeError("证书步骤失败，未切换代理")
            self.step(device,"启动引擎")
            self.start_engine(device)
            self._prepare_route(device)
        for device in targets:
            self.step(device,"配置代理")
            self.setup_proxy(device)
        for device in targets:
            self.step(device,"准备游戏")
            self.stop_game(device)
        self.started = True
        self.began=time.monotonic()
        self.phase="运行检查"
        for d in targets:
            self.note(d,"等待数据","已就绪，请在该实例正常进入游戏，直到公告页。","收到目标文件后会自动核验。")


        print("""
==================== 开始抓包 ====================
现在去目标模拟器里打开 FGO，**进到出现地球仪 / 公告页**（登录完成即可）。
· 停止请按一次 Ctrl+C 并等待收尾，不要直接关闭窗口
· 无参数运行时目标服全部导出后会自动停止
· 输出目录：%s
=================================================""" % self.run_dir)

        deadline = time.time() + self.args.duration if self.args.duration else None
        auto_stop = self.args.auto_stop or len(sys.argv) == 1
        last = 0.0
        while True:
            if self.cancel and self.cancel.is_set():
                break
            now = time.time()
            if deadline and now > deadline:
                print("\n[i] 到达 --duration 时间，停止抓包")
                break
            for device in targets:
                self.current=device
                if device.engine.poll() is not None:
                    raise RuntimeError("引擎已退出，停止并还原")
                if now - last >= 5:
                    self._check_route(device)
                    if not self._listening(device):
                        raise RuntimeError("引擎监听丢失")
            self.current=None
            for label, dest, size in self.export_ready():
                print("\n[★] %s 已导出：%s（%.1f MB）" % (label, dest.name, size / 1024 / 1024))
            if auto_stop and now - last >= 3 and self.all_exported():
                print("\n[i] 目标服已导出，自动停止")
                break
            if now - last >= 5:
                print("\n--- %s ---" % datetime.now().strftime("%H:%M:%S"))
                for line in self.monitor_once():
                    print(line)
                last = now
            if self.cancel:
                self.cancel.wait(1)
            else:
                time.sleep(1.0)

    def clean(self) -> int:
        print("[!] 无法确认上次运行的原配置和归属，未改动任何实例。请按原设置核对。")
        return 1


# ----------------------------------------------------------------- 日志
class _Tee:
    """把输出同时写到控制台和日志文件（异常退出时才有东西可查）。"""

    def __init__(self, stream, handle):
        self._stream = stream
        self._handle = handle

    def write(self, text):
        try:
            self._stream.write(text)
        except Exception:
            pass
        try:
            self._handle.write(text)
            self._handle.flush()
        except Exception:
            pass
        return len(text) if text else 0

    def flush(self):
        for obj in (self._stream, self._handle):
            try:
                obj.flush()
            except Exception:
                pass

    def isatty(self):
        return False


def _log_dir() -> Path:
    for candidate in (HERE / "logs", Path(os.environ.get("LOCALAPPDATA", "")) / "FGOCapture" / "logs"):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".writable"
            probe.write_text("x", encoding="utf-8")
            probe.unlink()
            return candidate
        except Exception:
            continue
    return HERE


def start_logging() -> None:
    """把 stdout/stderr 复制到 logs\run-<时间>.log，崩溃后能查原因。"""
    try:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = _log_dir() / ("run-%s.log" % stamp)
        handle = path.open("w", encoding="utf-8")
        sys.stdout = _Tee(sys.stdout, handle)
        sys.stderr = _Tee(sys.stderr, handle)
        print("[i] 日志：%s" % path)
        print("[i] 模式：%s" % ("exe" if FROZEN else "源码"))
    except Exception:
        pass


def emergency():
    message="程序异常，未确认收尾。请核对代理和联网。\n"+journal.fallback("APP04")
    if NO_WINDOW:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,message,"FGOCapture",16)
    else:
        print(message,file=sys.stderr)

def install_excepthook() -> None:
    import threading
    def hook(exc_type, exc, tb):
        if exc_type not in (KeyboardInterrupt,SystemExit):
            emergency()

    sys.excepthook = hook
    threading.excepthook=lambda args:hook(args.exc_type,None,None)

def _prepare_console() -> None:
    if NO_WINDOW:
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x8001)
        return
    """让中文在任何代码页下都能正常显示（exe 双击运行时尤其重要）。"""
    if os.name == "nt":
        try:
            os.system("chcp 65001 >nul 2>nul")
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace",
                               line_buffering=True)
        except Exception:
            pass


def _mitmdump_role(args: List[str]) -> int:
    """exe 自己充当抓包引擎（打包版没有独立 mitmdump.exe）。"""
    try:
        from mitmproxy.tools.main import mitmdump
    except Exception as exc:  # 依赖没打进去时给出明确提示
        print("[!] 内置 mitmproxy 加载失败：%r" % exc)
        return 2
    try:
        mitmdump(args)
    except SystemExit as exc:
        return int(exc.code or 0)
    except KeyboardInterrupt:
        return 0
    return 0


def main() -> int:
    global journal
    journal=diagnostics.Journal(HERE)
    _prepare_console()
    argv = sys.argv[1:]
    if argv == ["--version"]:
        print("FGOCapture", CANDIDATE)
        return 0
    if argv[:1] != ["--mitmdump"]:   # 抓包引擎子进程不写日志，避免三份
        install_excepthook()
        start_logging()
    if argv[:1] == ["--mitmdump"]:
        return _mitmdump_role(argv[1:])
    if argv[:1] == ["--make-import"]:
        from make_import import main as import_main
        return import_main(argv[1:])

    parser = argparse.ArgumentParser(
        description="FGO 多模拟器抓包（"+"、".join(names.PUBLIC)+"）")
    parser.add_argument("--adb", help="adb.exe 路径")
    parser.add_argument("--out", help="输出根目录（默认 out/<时间戳>）")
    parser.add_argument("--port-base", type=int, default=8081, help="起始代理端口")
    parser.add_argument("--adb-version", action="store_true", help="只检查本地 ADB 版本，不连接设备")
    parser.add_argument("--only", help="按原渠道键筛选，逗号分隔")
    parser.add_argument("--serial", action="append", help="仅选择 --list 列出的实例，可重复")
    parser.add_argument("--start", action="store_true", help="确认启动抓包，搭配 --serial 使用")
    parser.add_argument("--check-trust", action="store_true", help="单实例只读检查现有信任配置，不启动引擎或游戏")
    parser.add_argument("--network-test", action="store_true", help="指定单个在线实例，仅合成 HTTP，不切换系统代理")
    parser.add_argument("--test-web", action="store_true", help="诊断时额外转发 Microsoft 联网检查 HEAD")
    parser.add_argument("--map", help="手动映射：设备序列号=渠道键")
    parser.add_argument("--list", action="store_true", help="只列出设备识别结果")
    parser.add_argument("--dry-run", action="store_true", help="发现设备并打印计划，不请求 root 或写代理")
    parser.add_argument("--clean", action="store_true", help="已停用跨会话清理，避免误删原配置")
    parser.add_argument("--launch", action="store_true", help="先用 ldconsole 启动物理实例")
    parser.add_argument("--duration", type=int, default=0, help="抓多少秒后自动停（0=一直抓）")
    parser.add_argument("--flow-dump", action="store_true", help="额外写 traffic.flow（可用 mitmweb 打开）")
    parser.add_argument("--keep-ca", action="store_true", help="退出时不卸载系统证书")
    parser.add_argument("--ignore", help="不做解密的域名正则（逗号分隔），默认已排除部分登录服务等")
    parser.add_argument("--auto-stop", action="store_true",
                        help="所有服都拿到导入文件后自动停止（不带参数双击运行时默认开启）")
    parser.add_argument("--no-kill", action="store_true",
                        help="不要自动结束正在运行的 FGO 进程（默认会结束，否则旧进程不认新证书）")
    parser.add_argument("--keep-all", action="store_true",
                        help="抓完保留全部中间文件；默认只留「导入文件」")
    args = parser.parse_args()
    if args.check_trust and (len(args.serial or []) != 1 or args.start or args.network_test
                             or args.launch or args.clean or args.dry_run or args.list or args.map):
        parser.error("--check-trust 必须指定单个 --serial，不能与启动、映射或其他模式混用")
    if args.test_web and not args.network_test:
        parser.error("联网诊断选项只允许与 --network-test 联用")
    if args.launch and (args.list or args.dry_run or args.serial):
        parser.error("只读检查或指定实例时不能联用 --launch")

    capture = Capture(args)
    capture.journal=journal
    try:
        if args.adb_version:
            adb=capture._adb()
            where="内置" if Path(adb.path).parent==RES_DIR/"adb" else "所选"
            print(where+" ADB "+adb.version)
            return 0
        if args.network_test:
            return capture.network_test()
        return capture.clean() if args.clean else capture.run()
    except KeyboardInterrupt:
        return 130
    except SystemExit:
        raise
    except Exception as exc:
        if NO_WINDOW:
            emergency()
        else:
            print("[!] 出错：%r" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
