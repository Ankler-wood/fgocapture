"""Short, allowlisted messages shared by CLI and the desktop session."""
from server_names import REGIONS
import base64
import errno
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import unquote_to_bytes

class Problem(RuntimeError):
    def __init__(self,status,reason,action):
        self.details=(status,reason,action)
        super().__init__(" ".join(self.details))

CLIENT="请核对指定路径或将完整压缩包重新解压到独立目录，再检测。程序已内置 ADB。"
CONNECT="确认目标已启动、模拟器端允许本机调试连接，再重新检测。"
ROOT="此旧系统路径需要已有的 ADB Root。请核对该实例的权限状态，或换已满足条件的实例。"
OUTPUT="请在有写权限和可用空间的独立目录重试，保留原文件。"
RESTORE="暂勿重试。核对该实例原代理、映射及联网，无法确认时请原配置维护者恢复。"
RETRY="请等收尾结束后重新检测，再选择目标。"
def adb_problem(proc):
    msg=(proc.stderr+" "+proc.stdout).lower()
    if "unauthorized" in msg or "not authorized" in msg:
        return Problem("等待授权","模拟器尚未授权 ADB。","核实是自己的电脑和实例，处理授权后重新检测。")
    if "offline" in msg or "device not found" in msg or ("device '" in msg and "not found" in msg):
        return Problem("连接中断","ADB 无法联系该实例。",CONNECT)
    if proc.returncode==124 or "timed out" in msg:
        return Problem("连接超时","ADB 未及时响应。",CONNECT)
    return Problem("操作失败","ADB 命令未完成，无法确认设备状态。",CONNECT)

def root_problem(proc):
    msg=(proc.stderr+" "+proc.stdout).lower()
    if "unauthorized" in msg or "offline" in msg:
        return adb_problem(proc)
    if proc.returncode==124 or "timed out" in msg or "timeout" in msg:
        return Problem("Root 确认超时","没有及时收到权限确认。",ROOT)
    if "production builds" in msg or "not supported" in msg:
        return Problem("Root 不可用","该系统明确不支持 ADB Root。","请改选支持该路径的实例。")
    if "disabled" in msg or "not enabled" in msg:
        return Problem("Root 未开启","模拟器明确报告 ADB Root 未启用。",ROOT)
    if any(t in msg for t in ("denied","not allowed","rejected","refused")):
        return Problem("Root 被拒绝","未获准使用 ADB Root。",ROOT)
    return Problem("Root 未确认","未确认 ADB 已取得 Root 权限。",ROOT)

def explain(exc,phase):
    if isinstance(exc,Problem):
        return exc.details
    if isinstance(exc,OSError):
        if exc.errno==errno.ENOSPC or getattr(exc,"winerror",0)==112:
            return "空间不足","磁盘可用空间不足。",OUTPUT
        if phase in ("输出检查","保存文件","收尾"):
            return "无法写入","目录无写权限、文件被占用或路径不可用。",OUTPUT
    msg=str(exc)
    if "端口" in msg or "已有反向映射" in msg:
        return "端口冲突","端口被占用或无法核实归属。","保留现有映射，等占用结束后重新检测。"
    if "映射" in msg or "回环" in msg:
        return "通路异常","反向映射或实例到引擎的连接未通过检查。",CONNECT
    if "引擎" in msg or phase=="启动引擎":
        return "引擎异常","引擎没有就绪、监听丢失或提前退出。","检查程序是否完整和端口是否空闲，收尾后重试。"
    if "代理" in msg:
        return "代理异常","代理已变化或未确认生效。","保留原设置，核对该实例的代理后重新检测。"
    if "证书" in msg or phase=="证书检查":
        return "证书条件不足","当前环境未通过证书检查。","请换可用实例，不要关闭校验或更改信任。"
    if "重复" in msg or "渠道" in msg:
        return "选择冲突","同一实例、渠道或输出目录被重复选择。","每台只选一个渠道，同一渠道只选一台。"
    if "实例" in msg or phase=="启动复查":
        return "请重新检测","设备连接、渠道或系统条件未通过复查。",CONNECT
    return "已停止","这一步未能完成。",RETRY

def reserve(folder):
    folder.mkdir(parents=True,exist_ok=True)
    if any(folder.iterdir()):
        raise Problem("已有文件","目标目录已有内容，未作为本次结果。","请选择新的空目录后重试。")
    # The addon only emits raw records >=20,000 bytes. Two copies are needed.
    if shutil.disk_usage(folder).free<40000:
        raise OSError(errno.ENOSPC,"space")
    with tempfile.TemporaryFile(dir=folder) as f:
        f.write(b"ok")
        f.flush()

def status(folder, filename=None):
    try:
        data=json.loads((folder/"status.json").read_text(encoding="utf8"))
        if isinstance(data,dict):
            region=data.get("region")
            if filename and "file_regions" in data:
                mapping=data["file_regions"]
                region=mapping.get(filename) if isinstance(mapping,dict) else ""
            return data.get("has_chaldea") is True, region if isinstance(region,str) and region in REGIONS else ""
    except (ValueError,OSError):
        pass
    return False,""

def _inventory(obj):
    # Follow known login envelopes, not arbitrary strings or echoed requests.
    # A failed response may carry stale cache entries alongside it.
    if isinstance(obj,dict) and isinstance(obj.get("response"),list):
        replies=[r for r in obj["response"] if isinstance(r,dict)]
        if replies and all(r.get("fail") or r.get("error") or r.get("success") is False for r in replies):
            return False
    todo=[obj]
    while todo:
        item=todo.pop()
        if isinstance(item,list):
            todo.extend(item)
        elif isinstance(item,dict):
            if item.get("error") or item.get("fail") or item.get("success") is False:
                continue
            if str(item.get("resCode","00")) not in ("00","0"):
                continue
            for key in ("userSvt","userSvtStorage","userItem","userServantList"):
                entries=item.get(key)
                if isinstance(entries,(dict,list)) and entries:
                    return True
            todo.extend(item[k] for k in ("response","success","cache","replaced","data","result")
                        if k in item)
    return False

def complete(raw, *, minimum=20000):
    if not raw or len(raw)<minimum:
        return False
    try:
        buf=raw.strip()
        if buf.startswith(b"ey"):
            buf=b"".join(unquote_to_bytes(buf).split())
            buf=base64.b64decode(buf+b"="*(-len(buf)%4),validate=True)
        obj=json.loads(buf)
        return _inventory(obj)
    except (ValueError,RecursionError):
        return False

def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").digest()

def publish(source,dest):
    raw=source.read_bytes()
    if not complete(raw):
        raise Problem("文件待核验","未确认完整的游戏数据，可能是错误响应或文件尚未写完。","仍在运行时可等待下一次检查，结束后请勿导入未确认的文件。")
    expected=hashlib.sha256(raw).digest()
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists():
        raise Problem("已有文件","目标文件已存在，未覆盖。",OUTPUT)
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False,suffix=".part") as f:
        tmp=Path(f.name)
    try:
        tmp.write_bytes(raw)
        if digest(tmp)!=expected or digest(source)!=expected:
            raise Problem("文件待核验","写入期间文件发生变化。","等待写入完成后再检查。")
        if os.name=="nt":
            tmp.rename(dest)  # Windows fails if another writer created the destination.
        else:
            os.link(tmp,dest)
    finally:
        tmp.unlink(missing_ok=True)
    return expected,len(raw)
