"""Windows onedir -> embedded zip -> GUI launcher -> optional Authenticode -> distribution."""
import argparse
from datetime import datetime
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(ROOT))
from diagnostics import VERSION
from tools.release_filter import audit

EXE = ROOT / "FGOCapture.exe"
ZIP = ROOT / f"FGOCapture-v{VERSION}.zip"
PAYLOAD = TOOLS / "app.zip"
ADB = ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll")
SIGNER = "2F68AC2B254BD0B848D6F654F9129E0AD5516FE4"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(*cmd):
    subprocess.run(cmd, cwd=ROOT, check=True)

def payload():
    for name in ADB:
        if not (TOOLS/"vendor/adb"/name).is_file():
            raise FileNotFoundError(name)
    os.environ.update(FGO_ONEDIR="1", PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0", SOURCE_DATE_EPOCH="1798588800")
    run(sys.executable, "-B", "tests/selftest_adb.py")
    run(sys.executable, "-B", "-m", "PyInstaller", "FGOCapture.spec",
        "--noconfirm", "--clean", "--log-level", "ERROR")
    bundle = ROOT/"dist/FGOCapture"
    for name in ADB:
        # Preserve vendor bytes even when the freezer postprocesses Windows binaries.
        shutil.copyfile(TOOLS/"vendor/adb"/name, bundle/"_internal/adb"/name)
    audit(bundle)
    with zipfile.ZipFile(PAYLOAD, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(bundle.rglob("*")):
            if not path.is_file():
                continue
            member = path.relative_to(bundle).as_posix()
            if not (member.startswith("_internal/") or member == EXE.name):
                raise ValueError(member)
            if (path.suffix.lower() in (".key",".pfx",".p12",".pem",".log",".flow",".cer")
                    and member != "_internal/certifi/cacert.pem"):
                raise ValueError(member)
            archive.writestr(zipfile.ZipInfo(member), path.read_bytes(), zipfile.ZIP_DEFLATED)
    print("Payload SHA-256", sha(PAYLOAD))

def tutorial(thumb, stamp, digest):
    text = (TOOLS/"tutorial.template.txt").read_text("utf-8-sig")
    return (text.replace("{{VERSION}}",VERSION).replace("{{BUILD}}",stamp)
            .replace("{{THUMB}}",thumb or "未签名").replace("{{SHA256}}",digest)
            + "\n\n附录一  项目 MIT 许可原文\n\n"+(ROOT/"LICENSE").read_text("utf-8-sig")
            + "\n\n附录二  第三方组件声明\n\n"+(ROOT/"THIRD-PARTY-NOTICES.md").read_text("utf-8-sig"))

def launcher(thumb, stamp):
    info = (TOOLS/"BuildInfo.template.cs").read_text("utf-8-sig")
    info = (info.replace("__APPZIP_SHA256__",sha(PAYLOAD)).replace("__BUILD_STAMP__",stamp)
            .replace("__VERSION__",VERSION).replace("__SIGNER_THUMB__",thumb))
    (TOOLS/"BuildInfo.cs").write_text(info, encoding="utf8")
    (TOOLS/"tutorial.txt").write_text(tutorial(thumb,stamp,"见 readme.txt"),encoding="utf8")
    run(Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe",
        "/nologo", "/target:winexe", "/platform:anycpu", "/optimize+", "/codepage:65001",
        "/out:FGOCapture.exe", "/resource:"+str(PAYLOAD)+",app.zip",
        "/resource:"+str(TOOLS/"tutorial.txt")+",tutorial.txt", "/reference:System.Windows.Forms.dll",
        "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll",
        TOOLS/"launcher.cs",TOOLS/"BuildInfo.cs")

def package(thumb,stamp):
    check = subprocess.check_output([EXE,"--verify"],cwd=ROOT,encoding="utf8")
    if VERSION not in check or sha(PAYLOAD) not in check or (thumb and check.count(thumb)<2):
        raise RuntimeError("Wrong version, payload or signing certificate")
    digest = sha(EXE)
    readme = tutorial(thumb,stamp,digest)
    for heading, filename in (("附录三  运行时和构建组件许可", "runtime.txt"),
                              ("附录四  Android Platform-Tools 36.0.0 原始通知", "platform-tools-36.0.0.txt")):
        notice = (TOOLS/"notices"/filename).read_text("utf-8-sig")
        if not notice.strip():
            raise RuntimeError("Empty notice: " + filename)
        readme += "\n\n" + heading + "\n\n" + notice
    (ROOT/"FGOCapture.exe.sha256").write_text(digest+"  FGOCapture.exe\n",encoding="ascii")
    with zipfile.ZipFile(ZIP,"x",zipfile.ZIP_DEFLATED) as z:
        z.write(EXE,EXE.name)
        z.writestr("readme.txt",readme.replace("\n","\r\n").encode("utf-8-sig"))
    with zipfile.ZipFile(ZIP) as z:
        if z.testzip() or z.namelist()!=["FGOCapture.exe","readme.txt"]:
            raise RuntimeError("Invalid archive")
    print(EXE.name,digest)
    print(ZIP.name,sha(ZIP))

if __name__=="__main__":
    os.chdir(ROOT)
    p=argparse.ArgumentParser()
    p.add_argument("--payload-only",action="store_true")
    p.add_argument("--sign",action="store_true",help="Use the existing release certificate only")
    opts=p.parse_args()
    if not opts.payload_only and (ZIP.exists() or EXE.exists()):
        raise FileExistsError("Use a clean checkout, existing distribution left untouched")
    payload()
    if not opts.payload_only:
        stamp=datetime.now().isoformat(timespec="seconds")
        thumb=SIGNER if opts.sign else ""
        launcher(thumb,stamp)
        if thumb:
            run("powershell.exe","-NoProfile","-File",TOOLS/"sign_exe.ps1")
        package(thumb,stamp)
