"""Feed synthetic bodies to the existing exporter without a live proxy."""
from pathlib import Path
import base64
import json
import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

def fence(event,args):
    if event.startswith(("socket.","subprocess.","os.system","os.startfile")):
        raise AssertionError(event)

with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    os.environ.update(FGO_OUTDIR=tmp,FGO_DISPLAY="简中服·安卓B")
    import fgo_addon as a
    sys.addaudithook(fence)
    cap=a.FgoCapture()
    cap.region="简中服-安卓区"
    hosts=["test-ios-fate.invalid","test-bili-fate.invalid","test-uo-fate.invalid",
           "fate-go.jp","fate-go.us","fate-go.com.tw","fate-go.co.kr","unknown.invalid"]
    expected=["简中服·iOS","简中服·安卓B","简中服·渠道服","日服","其他独立区服","繁中服","其他独立区服","区服待确认"]
    with patch.object(a,"datetime",wraps=a.datetime) as clock,patch.object(a,"_log") as log:
        from datetime import datetime
        clock.now.return_value=datetime(2000,1,1)
        for i,(host,label) in enumerate(zip(hosts,expected)):
            raw=json.dumps({"userSvt":[{"id":1}],"padding":str(i)*25000}).encode()
            if i%2:
                raw=base64.b64encode(raw)
            req=SimpleNamespace(pretty_host=host,path="/login/top")
            resp=SimpleNamespace(status_code=200,headers={"fake":"never-in-body"},get_content=lambda strict:raw)
            cap._maybe_export_chaldea(SimpleNamespace(request=req,response=resp),req.path)
            name=cap.chaldea_files[-1]
            assert cap.visible==label,(cap.visible,label)
            assert (Path(tmp)/"chaldea"/name).read_bytes()==raw
            assert json.loads((Path(tmp)/"status.json").read_text(encoding="utf8"))["file_regions"][name]==a.detect_region(host)
        assert len(set(cap.chaldea_files))==len(expected)
        cap._write_summary()
    summary=(Path(tmp)/"summary.md").read_text(encoding="utf8")
    assert all(label in summary for label in expected)
    assert not any(s in summary+str(log.call_args_list) for s in ("简中服-iOS区","简中服-安卓区","美服","韩服","fate-go","never-in-body"))
    print("PASS host evidence, cross-platform, same-second bodies, readable summary, no headers, unknown")