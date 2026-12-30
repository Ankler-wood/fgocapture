"""Offline server-label regression, synthetic responses only."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from selftest_compat import Fixture
import capture as c
import compat_ui as ui
import make_import as legacy
import server_names as n

assert n.PUBLIC==("简中服·安卓B","简中服·iOS","简中服·渠道服","繁中服","日服","其他独立区服")
assert not n.caption("unknown") and c.display_for("unknown")=="未识别FGO"
prefix="com.bilibili.fgo."
channels=("huawei honor xiaomi mi oppo vivo yyb tencent tx 4399 9game uc meizu "
          "samsung lenovo baidu 360 sogou mumu").split()
groups={}
for suffix in channels+["bilibili","bili","unlisted"]:
    probe=c.Device("sample",packages=[prefix+suffix])
    c.Capture._classify(None,probe)
    assert probe.key==("cn_channel" if suffix=="unlisted" else suffix)
    assert probe.display==(n.ANDROID if suffix in ("bilibili","bili") else n.CHANNEL)
    groups[suffix]=probe.channel_group
assert len({groups[x] for x in channels})==16
assert groups["bili"]==groups["bilibili"]
assert groups["mi"]==groups["xiaomi"]
assert groups["tencent"]==groups["tx"]==groups["yyb"]
assert groups["uc"]!=groups["9game"]
print("PASS all legacy suffixes and alias groups")
apps={
    "a":["com.aniplex.fategrandorder.en"], "b":["com.fategrandorder.kr"],
    "c":["com.fategrandch"], "d":["com.aniplex.fategrandorder"],
    "e":["com.bilibili.fatego"], "f":[prefix+"huawei"], "g":[prefix+"mi"],
    "h":[prefix+"xiaomi"], "i":[prefix+"test1",prefix+"test2",prefix+"honor"],
    "j":["com.fgo.unknown"], "k":[prefix+"bili"],
}
class Stub(Fixture):
    def __call__(self,*args,timeout=30):
        if args[3:]==("pm list packages",):
            return subprocess.CompletedProcess(args,0,"".join("package:"+p+"\n" for p in apps[args[1]]),"")
        return super().__call__(*args,timeout=timeout)

stub=Stub(dict.fromkeys(apps,"ready"))
with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp, contextlib.ExitStack() as stack:
    for obj,attr,value in [(c,"open_ports",lambda ports:[]),(c,"free_port",lambda x:x),
                           (c,"listener_hint",lambda s:"未知"),(c.time,"sleep",lambda _:None),
                           (c.Capture,"_adb",lambda self:stub)]:
        stack.enter_context(patch.object(obj,attr,value))
    args=SimpleNamespace(only=None,map=None,serial=None,launch=False,port_base=8081,out=Path(tmp)/"trial")
    cap=c.Capture(args)
    rows=cap.scan()
    d={r.device.serial:r.device for r in rows}
    selected={rows[i].device.serial for i in ui.defaults(rows,set(),set())}
    assert selected==set("abcdefgi"),(selected,[(r.device.serial,r.status) for r in rows])
    assert d["a"].display==d["b"].display==n.OTHER and d["a"].key!=d["b"].key
    assert d["c"].display==n.TRADITIONAL and d["d"].display==n.JAPAN
    assert d["g"].channel_group==d["h"].channel_group and d["k"].channel_group==d["e"].channel_group
    assert d["j"].display not in n.PUBLIC
    assert len({d["i"].choice_name(x) for x in d["i"].choices})==3
    view=object.__new__(ui.Window)
    view.rows=rows
    view.games={}
    view.preferred=set()
    view.declined=set()
    view.selected=ui.defaults(rows,set(),set())
    view.update=view.draw=lambda:None
    indices={r.device.serial:i for i,r in enumerate(rows)}
    view.toggle(indices["h"])
    assert indices["g"] not in view.selected and indices["f"] in view.selected
    view.switch(indices["i"],next(t for t in d["i"].choices if t[2].endswith("test2")))
    assert indices["i"] not in view.selected
    view.toggle(indices["i"])
    assert {indices[x] for x in "abfhi"}<=view.selected
    assert d["i"].key=="cn_channel" and d["i"].client.endswith(n.CHANNEL)
    cap.picked_apps={"i":d["i"]}
    args.map="i=cn_channel"
    cap.devices.clear()
    cap.discover()
    assert next(t for t in cap.devices if t.serial=="i").pkg==prefix+"test2"
    log=io.StringIO()
    with contextlib.redirect_stdout(log):
        cap.show_devices()
    assert not any(s in log.getvalue() for s in ("huawei","xiaomi","com.","美服","韩服","华为","小米"))
    print("PASS independent choices, aliases, multiple clients on one device, exact rescan, safe CLI")
    cap.devices=[d[k] for k in sorted(selected)]
    cap.assign()
    assert len(set(t.outdir for t in cap.devices))==len(selected)
    cap._prepare_output(cap.devices)
    expected=dict(zip("abcdefgi",["美服","韩服","繁中服","日服","简中服-iOS区","简中服-渠道服","简中服-安卓区",""]))
    sample={}
    sent=[]
    cap.send=sent.append
    for k,region in expected.items():
        file=d[k].outdir/"chaldea"/"toplogin_now.json"
        file.parent.mkdir()
        sample[k]=json.dumps({"userItem":[{"id":1}],"padding":k*25000}).encode()
        file.write_bytes(sample[k])
        status={"region":"简中服-安卓区","file_regions":{file.name:region},"has_chaldea":True}
        (d[k].outdir/"status.json").write_text(json.dumps(status),encoding="utf8")
    assert len(cap.export_ready())==len(selected)
    cap.verify_outputs()
    assert cap.verified==selected
    for k,region in expected.items():
        label,path,_,saved=cap.records[k]
        assert saved==region and path.read_bytes()==sample[k]
        assert path.name.startswith((n.caption(region) or "区服待确认")+"_")
    assert {cap.records[k][1].name for k in "ab"}=={"其他独立区服_toplogin.json","其他独立区服_02_toplogin.json"}
    assert cap.records["e"][1].name=="简中服·iOS_toplogin.json"
    assert not any(s in repr(sent) for s in ("美服","韩服","简中服-iOS区"))
    print("PASS exact result binding, six captions, unconfirmed, repeated names, no overwrite")
    old=Path(tmp)/"previous"/"game"/"old.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"response":{"headers":["EXCLUDE"],"body":sample["a"].decode()}}))
    raw=old.with_suffix(".raw")
    raw.write_bytes(sample["b"])
    with patch.object(legacy,"datetime") as clock,contextlib.redirect_stdout(io.StringIO()):
        clock.now.return_value.strftime.return_value="20000101-000000"
        one,two=legacy.make_import(old),legacy.make_import(raw)
    assert one!=two and one.read_bytes()==sample["a"] and two.read_bytes()==sample["b"]
    print("PASS previous JSON and raw, same timestamp, body bytes only")