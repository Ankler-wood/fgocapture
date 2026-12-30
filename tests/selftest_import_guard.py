"""Local fixtures only. No network, emulator or private input."""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
from unittest.mock import patch
from urllib.parse import quote_from_bytes

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import capture as c
import guidance as g


def body(**fields):
    return json.dumps(dict(fields, padding="x"*220000)).encode()


cache = {"replaced":{"userItem":[{"id":1}]}}
valid = body(cache=cache)
cn = body(response=[{"resCode":"00","success":{"userServantList":[{"id":2}]}}])
encoded = quote_from_bytes(base64.b64encode(cn),safe="").encode()
bad = [b"", b"{}", b"<html>"+b"x"*220000, valid[:-3], encoded[:-9],
       body(error="denied"), body(userSvt=[]), body(data={"userItem":[]}),
       body(success=False, cache=cache), body(response=[{"fail":{"reason":"test"}}],cache=cache),
       body(request={"userItem":[{"id":1}]}), body(success=True)]
assert not any(map(g.complete,bad))
assert all(map(g.complete,(valid,cn,encoded)))

with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    os.environ.update(FGO_OUTDIR=tmp,FGO_DISPLAY="简中服·安卓B")
    import fgo_addon as a
    import server_names as names

    routes={"game.fate-go.jp":"日服","game.fate-go.us":"其他独立区服"}
    for i in (1,3):
        routes[f"line{i}-s1-all.fate-go.com.tw"]="繁中服"
    for code, label in (("ios","简中服·iOS"),("bili","简中服·安卓B"),("uo","简中服·渠道服")):
        prefixes=[f"line{i}-s{1 if code=='uo' else 2}" for i in (1,2,3)]
        for prefix in prefixes + ([] if code=="uo" else ["le1"]):
            routes[f"{prefix}-{code}-fate.bilibiligame.net"]=label
    assert len(routes)==15
    for host,label in routes.items():
        assert a.GAME_HOST_RE.search(host) and names.caption(a.detect_region(host))==label

    addon=a.FgoCapture()
    req=NS(pretty_host="le1-ios-fate.bilibiligame.net",path="/ac.php?_key=toplogin")
    def submit(raw,status):
        resp=NS(status_code=status,get_content=lambda strict:raw,headers={"private":"FAKESECRET"})
        addon._maybe_export_chaldea(NS(request=req,response=resp),req.path)
    with patch.object(a,"_log"):
        for raw in bad:
            submit(raw,200)
        for status in (206,302,403,503):
            submit(valid,status)
        assert not addon.chaldea_files
        submit(encoded,200)
        assert addon.visible=="简中服·iOS"
        assert (Path(tmp)/"chaldea"/addon.chaldea_files[0]).read_bytes()==encoded
        addon.auth={"authkey":"FAKESECRET"}
        addon._write_summary()
        assert "FAKESECRET" not in (Path(tmp)/"summary.md").read_text(encoding="utf8")

    import make_import as legacy
    old=Path(tmp)/"prior"
    old.mkdir()
    fixture=old/"response.raw"
    flow=old/"error.json"
    flow.write_text(json.dumps({"response":{"status":503,"body":valid.decode()}}))
    with contextlib.redirect_stdout(io.StringIO()):
        for payload in bad:
            fixture.write_bytes(payload)
            assert legacy.main([str(fixture)])==1
        assert legacy.main([str(flow)])==1
        assert not list(old.glob("toplogin*"))
        fixture.write_bytes(b'{"userSvt":[{"id":1}]}')
        assert legacy.make_import(fixture).read_bytes()==fixture.read_bytes()
    t=Path(tmp)
    cap=c.Capture(NS())
    d=c.Device("fake",display="日服",outdir=t/"slot")
    cap.devices=[d]
    cap.guarded_output.add("fake")
    cap.run_dir=t
    folder=d.outdir/"chaldea"
    folder.mkdir(parents=True)
    (folder/"toplogin_bad.json").write_bytes(valid[:-3]+b" "*2000)
    with contextlib.redirect_stdout(io.StringIO()):
        cap.export_ready()
        assert not cap.exported
        (folder/"toplogin_valid.json").write_bytes(valid)
        cap.export_ready()
        assert cap.records["fake"][1].read_bytes()==valid
print("PASS 15 routes, cross-login, raw body, invalid replies, recovery and summary")
