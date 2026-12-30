"""In-memory event journal. Never read logs, game files or exception strings."""
from datetime import datetime
import os
from pathlib import Path
import tempfile
import threading
import zipfile

VERSION="1.0.8"
STEPS=("初始化","检测","启动复查","权限确认","证书检查","输出检查","启动引擎",
       "配置代理","准备游戏","运行检查","保存文件","收尾","结果","导出报告","界面","后台")

# (stable code, known status, possible explanation, suggested action)
ISSUES=[
    ("ADB01","客户端缺失","本地客户端未找到","核对指定路径，或在独立目录重新完整解压内置 ADB"),
    ("ADB02","客户端不可执行","程序可能不可读或被占用","核对本地程序和配套文件后重试"),
    ("ADB03","客户端异常","版本检测失败，可能缺少组件","重新完整解压后再检测"),
    ("ADB04","服务异常","本机 ADB 服务未返回设备列表","核对本机服务与模拟器状态后重新检测"),
    ("ADB05","无法连接","客户端或服务未响应","核对程序完整性与本机服务后重新检测"),
    ("ADB06","连接未建立","本机端口拒绝连接，实例未确认","核对模拟器调试连接和实例状态"),
    ("ADB07","未发现设备","可能尚在启动或连接尚未建立","核对实例和模拟器端调试连接后重新检测"),
    ("ADB08","未连接","连接离线或指定目标不可用","核对实例运行状态和调试连接"),
    ("ADB09","等待授权","模拟器未授权连接","仅在核实自己的电脑和实例后处理授权，再检测"),
    ("ADB10","连接中断","设备不再响应","等收尾后核对该实例和连接"),
    ("ADB11","连接超时","设备未及时响应","等实例启动完成后再检测"),
    ("ADB12","操作失败","调试命令未完成","核实连接和授权，再检测"),
    ("DEV01","地址冲突","地址归属不明","选择独立且可识别的实例"),
    ("DEV02","无法判断","身份、系统或能力未核实","等启动完成再检测或改选其他实例"),
    ("DEV03","系统不支持","缺少所需的反向映射能力","改选通过检测的实例"),
    ("DEV04","未识别游戏","未发现支持的客户端","核对游戏所在实例及渠道"),
    ("DEV05","选择冲突","实例、渠道或输出位置重复","每台只选一个渠道，同一渠道只选一台"),
    ("DEV06","请重新检测","设备状态或选择可能已变化","重新检测并核对实例"),
    ("DEV07","缺少组件","无法完成网络自检","选择具备自检组件的实例"),
    ("DEV08","进程未确认","无法核实游戏运行状态","核对连接及实例运行情况"),
    ("TLS01","证书条件不足","当前信任条件未通过检查，能联网也可能无法抓包","核对时间或改选可用实例，勿关闭校验或更改信任"),
    ("NET01","配置冲突","已有代理或挂载，无法安全继续","保留原配置，核对前次收尾或换空闲实例"),
    ("NET02","端口占用","已有反向映射","保留现有映射，等待原任务结束"),
    ("NET03","端口冲突","端口占用或归属不明","等占用结束后重新检测"),
    ("NET04","通路异常","反向映射或引擎连接检查失败","核对连接和映射，等收尾后再检测"),
    ("NET05","代理异常","代理变化或未确认生效","保留原设置，核对代理和联网"),
    ("NET06","引擎异常","引擎未就绪或监听中断","核对安装包和端口占用，等收尾后再试"),
    ("OUT01","空间不足","可用存储不足","在空间充足的本地目录重试"),
    ("OUT02","无法写入","目录权限、路径或文件占用问题","换可写的空目录再试"),
    ("OUT03","已有文件","目标已有内容","保留原文件，使用新目录"),
    ("OUT04","文件待核验","文件可能仍在生成或格式未确认","等待后续结果，勿导入未确认文件"),
    ("OUT05","文件已变化","最终核验未通过","勿导入该文件，核对写入权限和空间"),
    ("OUT06","路径异常","输出名称无效","核对渠道选择和输出位置"),
    ("END01","代理恢复未确认","连接中断或代理已变化","暂勿重试，核对原代理和联网"),
    ("END02","映射清理未确认","连接中断或映射已变化","暂勿重试，请维护者核对原映射"),
    ("END03","临时挂载清理未确认","连接或清理检查失败","暂勿重试，核对该实例的原有配置"),
    ("END04","引擎退出未确认","进程可能仍在退出","暂勿重试，请核对本次引擎状态"),
    ("END05","收尾中断","未能完成全部检查","暂勿重试，核对原代理、映射和联网"),
    ("APP01","扫描异常","检测意外中断","核对客户端与实例后重新检测"),
    ("APP02","步骤异常","未能进一步确定原因","先核对收尾状态，再决定是否重试"),
    ("APP03","界面异常","窗口初始化或交互异常","核对安装包完整性及收尾状态"),
    ("APP04","后台异常","任务意外中断","先核对收尾及联网，保留脱敏报告"),
    ("REP01","报告未保存","位置不可用、权限或空间不足","另选本地可写目录重试"),
    ("REP02","文件夹未打开","文件管理器不可用","按窗口路径手动查看"),
]
for n,status in enumerate(("Root 未开启","Root 被拒绝","Root 确认超时","Root 不可用","Root 未确认"),1):
    ISSUES.append(("ROOT0"+str(n),status,"该旧系统路径要求 ADB Root，权限检查未通过",
                   "核对该实例已有权限，或改选满足条件的实例"))
ERROR={code:(result,cause,action) for code,result,cause,action in ISSUES}
BY_STATUS={result:code for code,result,_,_ in ISSUES}
INFO={
    "OPEN":"启动诊断记录","SCAN":"开始检测","READY":"允许尝试，实际结果待确认",
    "PENDING":"允许尝试，启动时确认旧路径权限","START":"开始复查本批选择",
    "STEP":"进入此步骤","WAIT":"已就绪，等待目标数据","LONG":"仍在等待，可核对目标实例或停止并恢复",
    "FILE":"本次文件初检通过，等待收尾","OK":"文件最终核验通过，未验证导入结果",
    "NONE":"本次未确认导入文件","STOP":"收到停止请求","CLEAN":"开始核对临时配置",
    "PROXY":"代理还原检查通过","ROUTE":"本次映射清理检查通过","MOUNT":"临时挂载清理检查通过",
    "DONE":"批次结束","CANCEL":"取消选择保存位置","SKIP":"有共享或归属未确认的地址未计入",
    "IDLE":"本批未记录临时代理、映射或挂载变更",
}
STATES={"等待数据":"WAIT","仍在等待":"LONG","已生成":"FILE"}

def _stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")

class Journal:
    def __init__(self,base):
        self.folder=Path(base)/"错误报告"
        self._lock=threading.Lock()
        self._devices={}
        self._events=[]
        self.add("OPEN","初始化")

    def add(self,code,step,d=None):
        # Resolve private correlation keys in memory only. Store no runtime labels.
        if type(code)!=str or (code not in INFO and code not in ERROR):
            code="APP02"
        if type(step)!=str or step not in STEPS:
            step="后台"
        with self._lock:
            who="程序"
            if getattr(d,"serial",None):
                key=getattr(d,"binding",None) or ("serial",d.serial)
                idx=self._devices.setdefault(key,len(self._devices)+1)
                brand=getattr(d,"emulator",None)
                brand=brand if type(brand)==str and brand in ("MuMu","雷电") else "未知"
                sdk=getattr(d,"sdk",None)
                sdk=sdk if type(sdk)==int and 1<=sdk<=99 else "?"
                android=getattr(d,"android",None)
                major=android.split(".",1)[0] if type(android)==str else ""
                major=major if major.isascii() and major.isdigit() and 1<=len(major)<=2 else "?"
                who=f"D{idx:02d} {brand} Android {major} SDK {sdk}"
            self._events.append((_stamp(),who,step,code))

    def status(self,status,step,d=None):
        self.add(BY_STATUS.get(status,STATES.get(status,"APP02")),step,d)

    def scan(self,rows):
        if not rows:
            self.add("APP01","检测")
        if any(getattr(r.device,"skipped",0) for r in rows):
            self.add("SKIP","检测")
        for row in rows:
            d=row.device
            if row.ready:
                self.add("READY" if d.root or d.existing_trust else "PENDING","检测",d)
            elif not d.serial and row.status=="未连接":
                self.add("ADB07","检测")
            else:
                self.status(row.status,"检测",d)

    def snapshot(self):
        with self._lock:
            return tuple(self._events)

    def save(self,folder=None,events=None):
        return _write(Path(folder) if folder else self.folder,
                      self.snapshot() if events is None else events)

    def fallback(self,code):
        self.add(code,"界面" if code=="APP03" else "后台")
        for folder in (self.folder,Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())/"FGOCapture"/"错误报告"):
            try:
                return "脱敏报告仅存本机，请先查看再分享。\n"+str(self.save(folder))
            except Exception:
                continue
        return "报告未保存。请检查本地目录权限和空间，勿发送原始日志。"

def _render(events):
    report=["FGOCapture 错误报告  "+VERSION,"快照时间  "+_stamp(),
            "仅供本地排查。分享前请先查看。编号仅在本次打开期间有效。",
            "含历次检测与重试。历史问题不代表仍然存在，按日志顺序查看后续结果。",
            "网络状态  未实测外网连通性。仅列实际完成的配置检查，未确认时请先核对原配置和联网。",""]
    log=["时间 | 范围 | 步骤 | 代码 | 结果"]
    issues={}
    latest={}
    for when,who,step,code in events:
        if code in ERROR:
            result,cause,action=ERROR[code]
            issues[(who,step,code)]=(when,result,cause,action)
        else:
            result=INFO[code]
        line=f"{when} | {who} | {step} | {code} | {result}"
        log.append(line)
        latest[who.split()[0]]=line
    report+=["各编号最后一次记录（不代表仍在线）",*latest.values(),"","历史问题（同一步同类仅列最近一次）" if issues else "截至快照未记录错误。"]
    for (who,step,code),(when,result,cause,action) in issues.items():
        report.extend(["",f"{when}  {who}  ·  {step}  [{code}] {result}",
                       "可能原因  "+cause+"。","建议  "+action+"。"])
    report+=["","本次配置核对（按发生顺序）"]
    checks=[line for line,ev in zip(log[1:],events) if ev[3] in ("START","CLEAN","PROXY","ROUTE","MOUNT","IDLE","DONE") or ev[3].startswith("END")]
    report+=checks or ["暂无恢复检查记录。"]
    return {"错误报告.txt":"\r\n".join(report)+"\r\n","诊断日志.txt":"\r\n".join(log)+"\r\n"}

def _write(folder,events):
    if os.name=="nt":
        import ctypes
        for resolve in (folder.absolute,folder.resolve):
            path=resolve()
            if path.drive.startswith("\\") or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2,3,6):
                raise OSError("local drive only")
            if "导入文件" in path.parts:
                raise OSError("separate folder required")
    folder.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now().strftime("%Y%m%d-%H%M%S")
    with tempfile.NamedTemporaryFile(dir=folder,delete=False,suffix=".part") as f:
        tmp=Path(f.name)
    try:
        with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED) as z:
            for name,content in _render(events).items():
                z.writestr(name,content.encode("utf-8"))
        for n in range(10000):
            dest=folder/("FGOCapture-诊断-"+stamp+(f"-{n}" if n else "")+".zip")
            try:
                if os.name=="nt":
                    tmp.rename(dest)
                else:
                    os.link(tmp,dest)
                return dest
            except FileExistsError:
                continue
        raise FileExistsError()
    finally:
        tmp.unlink(missing_ok=True)
