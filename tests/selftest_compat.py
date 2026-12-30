import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
"""Device discovery, selection and last-moment changes. No live transports."""
import contextlib,io,sys,subprocess
from unittest.mock import patch
import capture as c
import compat_ui

assert __debug__
def fence(event,args):
    if event.startswith(("subprocess.","socket.","os.system","os.startfile")):
        raise AssertionError(event)
sys.addaudithook(fence)

class Fixture(c.Adb):
    def __init__(self,scene):
        self.scene=scene
        self.path="fixture"
        self.events=[]
        self.denied=[]
    def __call__(self,*args,timeout=30):
        def ok(msg="",rc=0):
            return subprocess.CompletedProcess(args,rc,msg+"\n","")
        self.events.append(args)
        if args==("devices",):
            return ok("List of devices attached\n"+"".join(
                k+"\t"+(tag if tag in ("unauthorized","offline") else "device")+"\n"
                for k,tag in self.scene.items()))
        flag,serial,action,*rest=args
        assert flag=="-s"
        tag=self.scene[serial]
        if action=="reverse" and rest==["--list"]:
            return ok("localabstract tcp:8081 tcp:8081" if tag=="busy" else "")
        if action=="shell":
            q=rest[0]
            if q.startswith("getprop"):
                if tag=="error":return ok(rc=1)
                sdk={"old":"19","unknown":"?","ready":"32","new":"35","cert":"35","match":"35"}.get(tag,"31")
                return ok("M\n"+("15" if sdk=="35" else "12")+"\n"+sdk+"\nMuMu\nOEM\nx86")
            if q=="pm list packages":
                return ok("package:"+("android" if tag=="missing" else "com.aniplex.fategrandorder" if tag=="jp" else "com.bilibili.fatego"))
            if q=="id -u":return ok("2000" if tag=="check" else "0")
            if q.startswith("settings get global "):
                return ok("proxy.invalid:9999" if tag=="proxy" and q.endswith(" http_proxy") else "null")
            if q.startswith("if [ -d /apex/"):return ok("apex" if tag in ("new","cert","match") else "legacy")
            if q.startswith("i=0; while true;"):
                return ok("-----BEGIN CERTIFICATE-----\neA==\n-----END CERTIFICATE-----" if tag=="match" else "")
            if q=="toybox":return ok("cat" if tag=="no-nc" else "cat nc")
            if q.startswith("grep -c ") and q.endswith("/proc/self/mountinfo"):
                return ok("1" if tag=="mount" else "0",0 if tag=="mount" else 1)
        self.denied.append(args)
        raise AssertionError(args)

def execute(scene,select=(),change=None):
    stub=Fixture(scene)
    captured=[]
    statuses={}
    def choose(scan,version):
        rows=scan()
        assert not stub.denied
        statuses.update({r.device.serial:r.status for r in rows})
        if change:
            stub.scene=change
        return [r for r in rows if r.device.serial in select]
    def ca_identity(self,d):
        if stub.scene[d.serial]=="new":raise RuntimeError("CA_MISSING")
        return "00000000",c.hashlib.sha256(b"x").digest()
    def capture(self,targets):
        captured.extend(d.serial for d in targets)
    log=io.StringIO()
    with contextlib.ExitStack() as st:
        for obj,attr,value in [(c,"FROZEN",True),(c,"_prepare_console",lambda:None),
                (c,"install_excepthook",lambda:None),(c,"start_logging",lambda:None),
                (c,"open_ports",lambda ports:[]),(c,"free_port",lambda x:x),
                (c,"listener_hint",lambda s:"未知"),(c.time,"sleep",lambda _:None),
                (c.Capture,"_adb",lambda self:stub),(c.Capture,"_ca_identity",ca_identity),
                (c.Capture,"_prepare_output",lambda self,targets:None),
                (c.Capture,"_capture",capture),(compat_ui,"choose",choose),(sys,"argv",["FGOCapture.exe"])]:
            st.enter_context(patch.object(obj,attr,value))
        st.enter_context(contextlib.redirect_stdout(log))
        rc=c.main()
    assert not stub.denied and "AssertionError" not in log.getvalue(),(stub.denied,log.getvalue())
    return statuses,rc,captured

checks={"ready":"可继续","new":"证书条件不足","match":"可继续","cert":"证书条件不足",
        "old":"系统不支持","unknown":"无法判断","error":"无法判断","missing":"未识别游戏",
        "offline":"未连接","unauthorized":"等待授权","proxy":"配置冲突","busy":"端口占用",
        "mount":"配置冲突","no-nc":"缺少组件","check":"可继续"}
for tag,status in checks.items():
    result=execute({"A":tag})
    assert result==({"A":status},0,[]),(tag,result)
    print("PASS read-only",tag,status)
for label,scene,select,change,expect in [
    ("single",{"A":"ready"},["A"],None,(0,["A"])),
    ("mixed isolation",{"A":"error","B":"ready","C":"new"},["B"],None,(0,["B"])),
    ("SDK 35 modeled match",{"A":"match"},["A"],None,(0,["A"])),
    ("two channels",{"A":"ready","B":"jp"},["A","B"],None,(0,["A","B"])),
    ("forged blocked selection",{"A":"new"},["A"],None,(1,[])),
    ("same channel",{"A":"ready","B":"ready"},["A","B"],None,(1,[])),
    ("lost after check",{"A":"ready"},["A"],{"B":"ready"},(1,[])),
    ("changed SDK",{"A":"ready"},["A"],{"A":"match"},(1,[])),
    ("changed app",{"A":"ready"},["A"],{"A":"jp"},(1,[])),
    ("proxy takeover",{"A":"ready"},["A"],{"A":"proxy"},(1,[])),
    ("second no longer ready",{"A":"ready","B":"jp"},["A","B"],{"A":"new","B":"jp"},(1,[]))]:
    result=execute(scene,select,change)
    assert result[1:]==expect,(label,result)
    print("PASS",label,"rc",result[1],"mock start",result[2])
print("PASS 26 cases, discovery + recheck read-only, start and transports simulated")
