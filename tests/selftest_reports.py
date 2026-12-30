"""Synthetic journal boundaries. No device, game, real logs or network access."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import re
import zipfile
import diagnostics as diag

SENSITIVE=("Lab-","fake-token-X","192.0.2.14","FAKE-ACCOUNT","账号占位","令牌占位",
           "PrivateUser","SensitiveDevice","SyntheticKey","fixture-body","toplogin",
           "BEGIN CERTIFICATE","userSvt","request-data","response-data","TRACE-SECRET",
           "synthetic-workspace","com.bilibili",":\\","http:","https:","127.0.0.1","adb.exe")

def validate(path,*codes):
    with zipfile.ZipFile(path) as z:
        assert not z.testzip() and not z.comment
        assert z.namelist()==["错误报告.txt","诊断日志.txt"]
        assert all(not m.extra and not m.comment for m in z.infolist())
        report,log=[z.read(name).decode("utf8") for name in z.namelist()]
    assert diag.VERSION in report and "未实测外网" in report
    assert all(secret not in report+log for secret in SENSITIVE)
    assert not re.search(r"\d+\.\d+\.\d+\.\d+|[A-Za-z0-9_-]{30,}",report+log)
    recorded=[]
    for line in log.splitlines()[1:]:
        stamp,who,step,code,result=line.split(" | ")
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d",stamp)
        assert re.fullmatch(r"程序|D\d+ (MuMu|雷电|未知) Android (\d{1,2}|\?) SDK (\d{1,2}|\?)",who)
        assert step in diag.STEPS
        assert result==(diag.ERROR[code][0] if code in diag.ERROR else diag.INFO[code])
        recorded.append(code)
    assert set(codes)<=set(recorded),(codes,recorded)
    return report,recorded

def test():
    import contextlib,io,queue,tempfile,threading,sys
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from unittest.mock import patch,Mock
    import capture as c,compat_ui as ui
    root=Path(__file__).resolve().parent
    def reject(event,args):
        if event.startswith(("socket.connect","subprocess.Popen","os.startfile")):
            raise AssertionError(event)
    sys.addaudithook(reject)
    private=" | ".join(SENSITIVE)
    with tempfile.TemporaryDirectory(dir=root,prefix="build-诊断-") as tmp:
        folder=Path(tmp)/"PrivateUser"/"本地 空格"
        j=diag.Journal(folder)
        first=j.snapshot()
        a=c.Device(private,android="15",sdk=35,emulator="MuMu",binding=(private,1),root=True)
        b=c.Device("B"+private,android=private,sdk=private,emulator=private,binding=(private,2))
        for d in (a,b):
            d.model=d.display=d.issue=d.pkg=d.number=d.previous_proxy=private
        j.scan([c.Assessment(a,"可继续",private,private,True),c.Assessment(b,"可继续",private,private,True)])
        j.add("WAIT","运行检查",a)
        report,codes=validate(j.save(),"READY","PENDING","WAIT")
        assert "未记录错误" in report and "D01 MuMu Android 15 SDK 35" in report and "D02 未知" in report
        assert not set(codes)&set(diag.ERROR)
        print("PASS no fabricated errors, waiting, device alias and OS allowlist")
        for code,status,_,_ in diag.ISSUES:
            j.status(status,"启动复查",a)
        j.add(private,private,b)
        j.status(private,private,b)
        j.scan([])
        j.add("OK","结果",a)
        j.add("NONE","结果",b)
        report,codes=validate(j.save(),*diag.ERROR,"OK","NONE")
        assert "建议" in report and "可能原因" in report
        assert validate(j.save(events=first))[1]==["OPEN"]
        print("PASS all",len(diag.ERROR),"issue codes, multiple results, unknown status and frozen snapshot")
        folder.mkdir(exist_ok=True,parents=True)
        with patch.object(diag,"datetime",wraps=diag.datetime) as clock:
            clock.now.return_value=diag.datetime(2026,12,30,17,0,0)
            with ThreadPoolExecutor(5) as pool:
                names=list(pool.map(lambda _:j.save(folder),range(10)))
            assert len(set(names))==10 and all(validate(p)[1]==codes for p in names)
        print("PASS concurrent same-second 10 archives, unique, Chinese paths, valid CRC and exact schema")
        with patch.object(zipfile.ZipFile,"writestr",side_effect=OSError(private)):
            try:j.save(folder)
            except OSError:pass
            else:raise AssertionError()
            assert not list(folder.glob("*.part"))
        j.folder=folder/"occupied"
        j.folder.write_text(private)
        with patch.dict(diag.os.environ,LOCALAPPDATA=str(folder)):
            hint=j.fallback("APP03")
            assert "本机" in hint
            validate(Path(hint.splitlines()[-1]),"APP03")
            with patch.object(j,"save",side_effect=OSError(private)):
                assert "未保存" in j.fallback("APP04")
        assert j.folder.read_text()==private
        print("PASS failed write cleanup, GUI unavailable fallback, both folders blocked")
        w=ui.Window.__new__(ui.Window)
        w.journal=j
        w.root=Mock()
        w.show_report=Mock()
        w.report_queue=queue.Queue()
        w.report_folder=j.folder
        w.saving=False
        w.mode="active"
        w.cancel=threading.Event()
        w.export()
        w.report_queue.put(w.report_queue.get(timeout=4))
        w.check_report()
        assert w.report_error and not w.saving
        with patch("tkinter.filedialog.askdirectory",return_value=""):
            w.choose_folder()
            assert "取消" in w.report_text
        with patch("tkinter.filedialog.askdirectory",return_value=str(folder)):
            w.choose_folder()
            w.report_queue.put(w.report_queue.get(timeout=4))
            w.check_report()
        assert not w.saving and not w.report_error and not w.cancel.is_set()
        validate(w.report_path,"CANCEL","REP01")
        with patch.object(ui.os,"startfile",side_effect=OSError(private)):
            w.open_report()
            assert w.report_error and private not in w.report_text
        w.callback_error(Exception,Exception(private),None)
        validate(j.save(folder),"REP02","APP03")
        print("PASS callback failure, save error/cancel/reselect/failed open, active task retained")
        cap=c.Capture(SimpleNamespace(keep_ca=False))
        cap.journal=diag.Journal(folder/"mixed")
        cap.devices=[a,b]
        cap.flags={a.serial:{"proxy":True,"reverse":True,"ca":True},b.serial:{"proxy":True}}
        def restoration(d,state):
            if d is a:raise ValueError(private)
        cap._restore_proxy=restoration
        cap._route=cap._ca_mounted=Mock(side_effect=RuntimeError(private))
        cap.send=Mock()
        def session(rows):
            cap.shutdown(False)
            cap.exported={b.serial}
            cap.verified={b.serial}
            cap.records[b.serial]=("",folder/private[:8],None,"")
            raise c.guide.Problem("引擎异常",private,private)
        cap._session=session
        with contextlib.redirect_stdout(io.StringIO()):
            assert cap.execute([SimpleNamespace(device=d) for d in (a,b)])==1
        report,codes=validate(cap.journal.save(),"PROXY","END01","END02","END03","NET06","OK","NONE")
        assert "D01" in report and "D02" in report
        print("PASS mixed per-instance restore success/failure, engine exception and partial result")
        with patch.object(c,"journal",cap.journal,create=True),patch.object(c,"NO_WINDOW",False),contextlib.redirect_stderr(io.StringIO()):
            old=(sys.excepthook,threading.excepthook)
            try:
                c.install_excepthook()
                sys.excepthook(Exception,Exception(private),None)
                threading.excepthook(SimpleNamespace(exc_type=Exception))
            finally:
                sys.excepthook,threading.excepthook=old
        assert sum("APP04" in validate(p)[1] for p in cap.journal.folder.glob("*.zip"))==2
        print("PASS uncaught main/thread fallback, no raw exception, no shell or network")

if __name__=="__main__":
    assert __debug__
    test()
