import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
"""No live ADB, sockets, credentials, or previous export paths."""
import base64,contextlib,errno,io,json,sys,subprocess,tempfile,time
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import capture as c,compat_ui as ui,guidance as g
from offline import Lab

assert __debug__
class Fake(c.Adb):
    def __init__(self,msg="",rc=0,uid="2000"):
        self.msg,self.rc,self.uid=msg,rc,uid
        self.calls=[]
    def __call__(self,*args,timeout=5):
        self.calls.append(args[-1])
        if args[-1]=="id -u":return subprocess.CompletedProcess([],0,self.uid,"")
        assert args[-1]=="root"
        return subprocess.CompletedProcess([],self.rc,"",self.msg)

with patch.object(c.time,"sleep",lambda _:None):
    for reply,rc,want in [("Root is disabled",1,"Root 未开启"),("permission denied",0,"Root 被拒绝"),
            ("adbd cannot run as root in production builds",0,"Root 不可用"),("timeout",124,"Root 确认超时"),
            ("unknown fake-private",1,"Root 未确认"),("restarting adbd as root",0,"Root 未确认"),
            ("device offline",1,"连接中断"),("unauthorized",1,"等待授权")]:
        f=Fake(reply,rc)
        try:f.root("Lab")
        except g.Problem as e:assert e.details[0]==want and "fake-private" not in str(e),e
        else:raise AssertionError(want)
        assert f.calls.count("root")==1
    f=Fake(uid="0")
    assert f.root("Lab") and f.calls==["id -u"]
print("PASS 9 Root outcomes: disabled, denied, unsupported, timeout, unknown x2, offline, unauthorized, already available")

def row(serial,key,ready=True,have=True):
    return c.Assessment(c.Device(serial,key=key,display=key,root=have),"","", "",ready)
rows=[row("B","jp",have=False),row("C","jp"),row("A","cn",have=False),row("X","xx",False)]
assert ui.defaults(rows,set(),set())=={1,2}
assert ui.defaults(rows,{("serial","A")},{("serial","B")})=={0}
rows[0].ready=False
rows.append(row("Y","hk"))
assert ui.defaults(rows,{("serial","A")},{("serial","B")})=={1,4}
print("PASS defaults, conflict priority, manual preference, deselection, newly available and no longer ready")
for case in ["dead","busy","root","launch","external","lost","later","legacy-only","partial-denied"]:
    lab=Lab(case).run()
    assert lab.rc==1
    if case in ("external","partial-denied"):
        assert "代理" in lab.cap.restore_errors["A"]
    if case in ("dead","busy","root","launch"):
        assert not lab.writes()
print("PASS engine, port, root, launch, ownership, loss, proxy activation, restoration failures")
def setup(folder):
    cap=c.Capture(SimpleNamespace())
    cap.run_dir=folder
    cap.devices=[c.Device(key,display=key,key=key,outdir=folder/key) for key in ("jp","cn")]
    return cap
def expect(fn,word):
    try:fn()
    except (g.Problem,OSError) as exc:assert word in g.explain(exc,"输出检查")[0]
    else:raise AssertionError(word)
with tempfile.TemporaryDirectory(dir=Path(__file__).parent,prefix="test-guidance-") as tmp:
    folder=Path(tmp)
    with patch.object(g.shutil,"disk_usage",return_value=SimpleNamespace(free=100)):
        expect(lambda:g.reserve(folder),"空间不足")
    with patch.object(g.tempfile,"TemporaryFile",side_effect=PermissionError("fake-sensitive")):
        expect(lambda:g.reserve(folder),"无法写入")
    cap=setup(folder/"existing")
    stale=cap.devices[0].outdir/"chaldea"/"toplogin_old.json"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    expect(lambda:cap._prepare_output(cap.devices),"已有文件")
    assert not cap.export_ready() and stale.read_bytes()==b"old"
    cap=setup(folder/"new")
    cap._prepare_output(cap.devices)
    sent=[]
    cap.send=sent.append
    cap.began=time.monotonic()-65
    assert len(cap.monitor_once())==2 and all(e[2]=="仍在等待" for e in sent)
    jp,cn=cap.devices
    raw=json.dumps({"userItem":[{"id":1}],"padding":"test"*6000}).encode()
    for d in cap.devices:
        (d.outdir/"chaldea").mkdir()
        (d.outdir/"status.json").write_text(json.dumps({"has_chaldea":True,"region":"日服" if d==jp else "简中服-安卓区","uid":"FAKE-PRIVATE"}))
        (d.outdir/"chaldea/toplogin_fake.decoded.json").write_bytes(raw)
    assert not cap.export_ready() and not cap.all_exported()
    (jp.outdir/"chaldea/toplogin_now.json").write_bytes(raw)
    target=cn.outdir/"chaldea/toplogin_now.json"
    target.write_bytes(raw[:-1])
    assert len(cap.export_ready())==1 and not cap.all_exported() and cap.exported=={"jp"}
    assert not list((cap.run_dir/"导入文件").glob("cn*"))
    encoded=base64.b64encode(raw).replace(b"=",b"%3D")
    target.write_bytes(encoded)
    with patch.object(g,"publish",side_effect=OSError(errno.ENOSPC,"fake")):
        assert not cap.export_ready() and cap.file_errors["cn"][0]=="空间不足"
    assert len(cap.export_ready())==1 and cap.all_exported() and not cap.file_errors
    assert not cap.export_ready() and cap.records["cn"][1].read_bytes()==encoded
    assert "FAKE-PRIVATE" not in repr(sent)
    cap.records["cn"][1].write_bytes(b"changed")
    cap.verify_outputs()
    assert not cap.all_exported() and cap.exported=={"jp"}
    assert not list((cap.run_dir/"导入文件").glob("*.part"))
    print("PASS write permission, disk, stale file, wait, status alone, decoded-only, truncated, plaintext, encoded, retry, mixed, integrity loss")
    cap.restore_errors["cn"]=["代理","映射"]
    cap._session=lambda picked:1
    cap.execute([row("cn","cn"),row("jp","jp")])
    assert sent[-1][2] and sent[-3][2]=="恢复待核对" and sent[-2][2]=="已生成"
    assert "未验证" in sent[-2][4] and "已导入" not in str(sent)
    print("PASS per-instance success and recovery warning independently retained")
