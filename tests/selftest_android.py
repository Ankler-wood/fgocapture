"""Check the compatibility wording against the read-only gate. No device access."""
import hashlib
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import capture as c

assert __debug__
def deny(event,args):
    if event.startswith(("subprocess.","socket.","os.system","os.startfile")):
        raise AssertionError(event)
sys.addaudithook(deny)

for sdk,store,match,expected in [
    (0,"legacy",False,"无法判断"),(20,"legacy",False,"系统不支持"),
    (21,"legacy",False,"可继续"),(31,"legacy",False,"可继续"),
    (33,"legacy",False,"可继续"),(33,"apex",False,"证书条件不足"),
    (34,"legacy",False,"证书条件不足"),(34,"apex",False,"证书条件不足"),
    (34,"apex",True,"可继续"),(35,"apex",False,"证书条件不足"),
    (35,"apex",True,"可继续"),(36,"apex",False,"证书条件不足")]:
    cap=c.Capture(None)
    d=c.Device("fixture",sdk=sdk,key="jp")
    cap._idle_proxy=lambda d:None
    cap._route=lambda d:[]
    cap._ca_mounted=lambda d:False
    cap._ca_identity=lambda d:("00000000",hashlib.sha256(b"x").digest())
    def shell(d,verb,query):
        assert verb=="shell"
        if query.startswith("if [ -d /apex/"):return store
        if query.startswith("i=0; while true;"):
            return "-----BEGIN CERTIFICATE-----\neA==\n-----END CERTIFICATE-----" if match else ""
        assert query=="toybox"
        return "nc"
    cap._checked=shell
    row=cap.assess(d)
    assert row.status==expected,(sdk,row.status)
    if row.ready:
        assert d.existing_trust==match and ("需要 ADB Root" in row.reason)==(not match)
    print("PASS",sdk,store,match,row.status)
