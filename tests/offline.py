"""Run the orchestrator with no subprocess, network, or user data."""
import contextlib
import io
import hashlib
from pathlib import Path
import re
import subprocess
import sys
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import capture as c


def fence(event, args):
    if event in ("subprocess.Popen", "os.system", "socket.__new__", "os.startfile"):
        raise AssertionError(event)


sys.addaudithook(fence)
proxy_keys=getattr(c.Capture,"_PROXY_KEYS",("http_proxy",))


class Engine:
    pid = 1234

    def __init__(self, lab, serial):
        self.lab, self.serial, self.code = lab, serial, None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 0
        self.lab.events.append((self.serial, "terminate"))

    def wait(self, timeout):
        assert self.code is not None
        return self.code


class Lab:
    path = "fake"

    def __init__(self, issue="", keys=("jp",), old="null"):
        self.issue, self.events, self.engines = issue, [], {}
        self.devices = [c.Device(chr(65+i), key=k, display=k) for i, k in enumerate(keys)]
        for d in self.devices:
            d.sdk = 31
        self.props = None
        self.data = {d.serial: {"http_proxy": old} for d in self.devices}
        self.routes = {d.serial: {} for d in self.devices}
        self.mounts = set()
        self.tick = 0

    def root(self, s):
        self.events.append((s, "root"))
        return self.issue != "root"

    def __call__(self, *a, timeout=30):
        assert a[0] == "-s"
        s, op, *params = a[1:]
        cmd = " ".join(params)
        self.events.append((s, op+" "+cmd))
        def result(out="", rc=0):
            return subprocess.CompletedProcess(a, rc, out, "" if not rc else "failed")
        if op == "reverse":
            routes = self.routes[s]
            if params[0] == "--list":
                return result("".join(f"localabstract {k} {v}\n" for k,v in routes.items()))
            if params[0] == "--remove":
                if self.issue == "remove":
                    return result(rc=1)
                routes.pop(params[1], None)
                return result()
            src, dst = params[-2:]
            if self.issue == "reverse" or ("--no-rebind" in params and src in routes):
                return result(rc=1)
            routes[src] = dst
            if self.issue == "mismatch":
                routes[src] = "tcp:9900"
            return result()
        assert op == "shell", op
        data = self.data[s]
        if cmd.startswith("getprop"):
            return result(self.props)
        if cmd == "pm list packages":
            return result("package:com.aniplex.fategrandorder\n")
        if cmd == "id -u":
            return result("2000\n")
        if cmd == "toybox":
            return result("nc\n")
        if cmd.startswith("if [ -d"):
            modern = self.issue.startswith("apex") and (s=="B" or len(self.data)==1)
            return result("apex" if modern else "legacy")
        if cmd.startswith("i=0; while true;") and "/cacerts/" in cmd:
            return result("-----BEGIN CERTIFICATE-----\ncHVibGljLWZpeHR1cmU=\n-----END CERTIFICATE-----\n" if self.issue=="apex-ok" else "")
        if cmd.startswith("settings "):
            _,verb,scope,key,*vals = cmd.split()
            assert scope == "global"
            if verb == "get":
                if self.issue == "query":
                    return result(rc=1)
                return result(data.get(key, "null")+"\n")
            assert key in proxy_keys, key
            if verb == "delete":
                if self.issue=="partial-denied" and key=="global_http_proxy_host":
                    return result(rc=1)
                data[key] = "null"
                if self.issue=="late-takeover" and key=="global_http_proxy_host":
                    data.update(http_proxy="other.invalid:8888",global_http_proxy_host="other.invalid",
                                global_http_proxy_port="8888")
                return result("Deleted 1 rows\n")
            value = vals[0].strip("'")
            if self.issue == "denied":
                return result(rc=1)
            if self.issue == "ignored":
                return result()
            if self.issue == "restore" and value == ":0":
                return result(rc=1)
            data[key] = value
            if key=="http_proxy" and value and self.issue!="legacy-only" and len(proxy_keys)>1:
                host, port = value.split(":")
                data.update(global_http_proxy_host=host, global_http_proxy_port=port)
            if self.issue == "second" and s == "B" and value.startswith("127."):
                return result(rc=124)
            if value.startswith("127."):
                if self.issue == "put-interrupt":
                    raise KeyboardInterrupt()
                if self.issue == "put-timeout":
                    return result(rc=124)
            return result()
        if cmd.startswith("ip route"):
            return result("default via 10.0.2.1 dev eth0")
        if cmd.startswith("umount "):
            self.mounts.discard(s)
            return result()
        if "toybox nc" in cmd:
            if self.issue == "path":
                return result(rc=1)
            token = re.search(r"[0-9a-f]{32}", cmd)[0]
            if self.issue == "wrong":
                token = "other"
            if self.issue == "race":
                data.update(http_proxy="other.invalid:8999")
            return result("HTTP/1.1 400 Bad Request\nServer: mitmproxy 12.3.1\n\nBad HTTP request line: "+token)
        raise AssertionError(cmd)

    def shell(self, s, cmd, timeout=30):
        r = self("-s", s, "shell", cmd)
        return r.stdout+r.stderr

    def install(self, d, *args):
        self.events.append((d.serial, "install"))
        self.mounts.add(d.serial)
        return self.issue != "cert"

    def start(self, d):
        self.events.append((d.serial, "engine"))
        if self.issue == "interrupt" or (self.issue == "multi-interrupt" and d.serial == "B"):
            raise KeyboardInterrupt()
        if self.issue == "launch":
            raise OSError("synthetic")
        d.engine = self.engines[d.serial] = Engine(self, d.serial)
        self.cap.procs.append(d.engine)
        if self.issue == "dead":
            d.engine.code = 3

    def export(self):
        self.tick += 1
        if self.issue == "ctrl":
            raise KeyboardInterrupt()
        if self.tick == 1:
            if self.issue == "later":
                self.engines["A"].code = 2
            if self.issue == "external":
                self.data["A"]["http_proxy"] = "other.invalid:9000"
                self.routes["A"]["tcp:8081"] = "tcp:9000"
            if self.issue == "lost":
                self.routes["A"].clear()
        return []

    def run(self, *args):
        self.cap = cap = c.Capture.__new__(c.Capture)
        original_init = c.Capture.__init__
        def build(opts):
            original_init(cap, opts)
            cap._adb = lambda: self
            if not self.props:
                cap.discover = lambda: cap.devices.extend(self.devices)
            else:
                self.devices = lambda: ["A"]
            cap.ensure_ca = lambda: None
            cap._prepare_output = lambda targets: None
            def identity(d):
                if self.issue=="apex-absent":
                    raise RuntimeError("CA_MISSING")
                return "00000000", hashlib.sha256(b"public-fixture").digest()
            cap._ca_identity = identity
            cap.write_engine_config = lambda: None
            cap.cert_hash = lambda _: "mock"
            cap.install_ca = self.install
            cap._ca_mounted = lambda d: d.serial in self.mounts
            cap.stop_game = lambda d: self.events.append((d.serial, "stop_game"))
            cap.start_engine = self.start
            cap.write_run_readme = cap.cleanup_run = lambda: None
            cap.export_chaldea = lambda: []
            cap.export_ready = self.export
            cap.all_exported = lambda: self.tick >= (2 if self.issue in ("later","lost") else 1)
            cap.monitor_once = lambda: []
            return cap
        out = io.StringIO()
        def clock():
            if self.tick > 4:
                raise AssertionError("monitor did not stop")
            return self.tick * 10 + 100
        with contextlib.ExitStack() as st:
            for obj, name, value in [
                (c, "Capture", build), (c, "FROZEN", True), (c, "start_logging", lambda: None),
                (c, "_prepare_console", lambda: None), (c, "install_excepthook", lambda: None),
                (c, "free_port", lambda n:n), (sys, "argv", ["capture"]+(list(args) or (["--start","--auto-stop"] if len(proxy_keys)>1 else []))),
                (c.time, "time", clock), (c.time, "sleep", lambda _:None),
                (c, "run", self.fake_run), (Path, "exists", lambda _:False),
                (c, "open_ports", lambda _:[]), (sys, "stdin", Mock(isatty=lambda:True)),
                (__import__("builtins"), "input", lambda _: "" if self.issue=="cancel" else "START"),
                (Path, "is_file", lambda p:self.issue in ("apex-ok", "apex-mismatch")),
                (Path, "read_bytes", lambda p:b"public-fixture" if p.name=="mitmproxy-ca-cert.pem" else 1/0),
            ]:
                st.enter_context(patch.object(obj, name, value))
            st.enter_context(contextlib.redirect_stdout(out))
            self.rc = c.main()
        if self.props:
            self.devices = cap.devices
        self.log = out.getvalue()
        assert not re.search(r"\w+Error\(", self.log.replace("RuntimeError(", "").replace("OSError(", "")), self.log
        return self

    def fake_run(self, cmd, **kw):
        assert "netstat" in cmd[0].lower()
        text = "".join(f" TCP 127.0.0.1:{d.port} 0.0.0.0:0 LISTENING {999 if self.issue=='busy' else 1234}\n"
                       for d in self.cap.devices if d.engine)
        return subprocess.CompletedProcess(cmd, 0, text, "")

    def writes(self, s="A"):
        return [x.split()[-1] for a,x in self.events if a==s and "settings put global http_proxy" in x]


def regression():
    count = 0

    def passed(name, lab, rc, clean=True):
        nonlocal count
        assert lab.rc == rc, (name, lab.log, lab.events)
        assert all(e.poll() is not None for e in lab.engines.values())
        assert not lab.mounts
        if clean:
            assert not any(lab.routes.values()), lab.routes
        assert "orig.invalid" not in lab.log
        print("PASS", name, "rc", lab.rc, "writes", [lab.writes(d.serial) for d in lab.devices])
        count += 1

    for old in ("null", "", ":0"):
        lab = Lab(old=old).run()
        events = [x for _,x in lab.events]
        probe = next(x for x in events if "toybox nc" in x)
        assert (events.index("engine") < events.index("reverse --no-rebind tcp:8081 tcp:8081")
                < events.index(probe) < events.index("shell settings put global http_proxy 127.0.0.1:8081")
                < events.index("stop_game") < events.index("shell settings put global http_proxy :0")
                < events.index("reverse --remove tcp:8081") < events.index("terminate"))
        assert lab.data["A"]["http_proxy"] == old and lab.tick == 1
        passed("normal "+repr(old), lab, 0)
    lab = Lab("split").run()
    assert all(v=="null" for v in lab.data["A"].values())
    passed("split fields", lab, 0)
    lab = Lab("legacy-only").run()
    assert lab.data["A"]["http_proxy"]=="null" and "开始抓包" not in lab.log
    passed("unpropagated write rejected",lab,1)
    for issue in ("late-takeover","partial-denied"):
        lab=Lab(issue).run()
        assert "代理未确认还原" in lab.log
        assert lab.data["A"]["http_proxy"]==("other.invalid:8888" if issue=="late-takeover" else ":0")
        passed(issue,lab,1)
    lab=Lab(old=":0")
    lab.data["A"].update(global_http_proxy_host="",global_http_proxy_port="0",
                         global_http_proxy_exclusion_list="",global_proxy_pac_url="")
    original=lab.data["A"].copy()
    lab.run()
    assert lab.data["A"]==original
    passed("inactive split fields preserved",lab,0)
    for arg in ("--list","--dry-run","--clean"):
        lab = Lab(old="orig.invalid:9090").run(arg)
        assert not lab.events and lab.data["A"]["http_proxy"] == "orig.invalid:9090"
        passed(arg, lab, int(arg=="--clean"))
    for key in ("http_proxy","global_http_proxy_host","global_http_proxy_exclusion_list",
                "global_proxy_pac_url","global_http_proxy_port"):
        lab = Lab()
        lab.data["A"][key] = "orig.invalid:8888"
        lab.run()
        assert not lab.writes() and lab.data["A"][key] == "orig.invalid:8888" and ("A","root") not in lab.events
        passed("existing "+key, lab, 1)
    for case in ("root","query","cert","dead","launch","busy","path","wrong","reverse","interrupt"):
        lab = Lab(case).run()
        assert not lab.writes() and ("A","stop_game") not in lab.events
        assert "开始抓包" not in lab.log
        passed(case, lab, 130 if case == "interrupt" else 1)
    for case in ("denied","ignored","put-interrupt","put-timeout","later","lost","ctrl"):
        lab = Lab(case).run()
        assert lab.writes() and lab.data["A"]["http_proxy"] == "null"
        assert ("开始抓包" in lab.log) == (case in ("later","lost","ctrl"))
        passed(case, lab, 130 if case in ("put-interrupt","ctrl") else 1)
    lab = Lab("external").run()
    assert lab.routes["A"] == {"tcp:8081":"tcp:9000"} and lab.data["A"]["http_proxy"] == "other.invalid:9000"
    passed("external takeover", lab, 1, False)
    lab = Lab("race").run()
    assert not lab.writes() and lab.data["A"]["http_proxy"] == "other.invalid:8999"
    passed("proxy race", lab, 1)
    lab = Lab("mismatch").run()
    assert not lab.writes() and lab.routes["A"] == {"tcp:8081":"tcp:9900"}
    passed("wrong reverse", lab, 1, False)
    lab = Lab()
    lab.routes["A"]["tcp:8081"] = "tcp:8081"
    lab.run()
    assert not lab.writes() and lab.routes["A"] == {"tcp:8081":"tcp:8081"}
    passed("existing reverse", lab, 1, False)
    lab = Lab("restore").run()
    assert "代理未确认还原" in lab.log and lab.data["A"]["http_proxy"] == "127.0.0.1:8081"
    passed("restore refused (residual, warning expected)", lab, 1)
    lab = Lab("remove").run()
    assert lab.routes["A"] and lab.data["A"]["http_proxy"] == "null"
    passed("remove refused (residual, warning expected)", lab, 1, False)
    lab = Lab(keys=("jp","jp")).run()
    assert not lab.events
    passed("same directory", lab, 1)
    for case in ("","multi-interrupt","second"):
        lab = Lab(case, keys=("bilibili","jp")).run()
        assert all(v["http_proxy"]=="null" for v in lab.data.values())
        if case=="multi-interrupt":
            assert not lab.writes() and not lab.writes("B")
        else:
            assert lab.writes()[0]=="127.0.0.1:8081" and lab.writes("B")[0]=="127.0.0.1:8082"
        passed("multi "+case, lab, {"":0,"multi-interrupt":130,"second":1}[case])
    lab = Lab(keys=("jp","bilibili","")).run("--only","jp","--auto-stop")
    assert {s for s,x in lab.events} == {"A"}
    passed("only", lab, 0)
    lab = Lab("cancel").run("--serial","A")
    assert not lab.events
    passed("cancel at plan", lab, 0)
    lab = Lab(keys=("jp","jp")).run("--serial","B","--auto-stop","--start")
    assert {s for s,x in lab.events} == {"B"}
    passed("same region selected by serial", lab, 0)
    for product, brand in (("MuMu 12","MuMu"), ("LDPlayer 12","雷电"), ("Generic","未知")):
        for sdk, issue, rc in [(31,"",0),(32,"",0),(35,"apex-absent",1),(35,"apex-mismatch",1),
                              (35,"apex-ok",0),(35,"",1),(0,"",1)]:
            lab = Lab(issue)
            lab.props = f"phone\n{'15' if sdk==35 else '12'}\n{sdk or '?'}\n{product}\nOEM\nx86\n"
            lab.run()
            d, = lab.cap.devices
            assert d.emulator == brand and d.sdk == sdk
            assert (("A","root") in lab.events) == (sdk in (31,32))
            assert (("A","install") in lab.events) == (sdk in (31,32))
            assert bool(lab.writes()) == (rc == 0)
            assert lab.data["A"]["http_proxy"] == "null"
            assert ("开始抓包" in lab.log) == (rc == 0)
            passed(f"{product} SDK {sdk} {issue or 'legacy-only'}",lab,rc)
    lab = Lab("apex-mismatch", keys=("bilibili","jp"))
    lab.devices[1].sdk = 35
    lab.run()
    assert not lab.writes() and not lab.writes("B") and not lab.engines
    assert not any(x=="root" for s,x in lab.events) and any(s=="B" for s,x in lab.events)
    passed("mixed blocked before root",lab,1)
    for sdk,issue,rc in [(35,"apex-ok",0),(35,"apex-absent",1),(35,"apex-mismatch",1),(32,"",1)]:
        lab=Lab(issue)
        lab.devices[0].sdk=sdk
        lab.run("--check-trust","--serial","A")
        assert not lab.writes() and not lab.engines
        assert all(evt.startswith(("shell settings get","shell if [ -d","shell i=0;")) for _,evt in lab.events)
        passed("check-only SDK %d %s"%(sdk,issue),lab,rc)
    for filename, brand in [("MuMuVMMHeadless.exe","MuMu"),("MuMuNxDevice.exe","MuMu"),("ldplayer9box/VBoxNetNAT.exe","雷电"),
                           ("Other/VBoxNetNAT.exe","未知")]:
        outputs = [subprocess.CompletedProcess([],0,"TCP 127.0.0.1:5559 0.0.0.0:0 LISTENING 1234",""),
                   subprocess.CompletedProcess([],0,"C:/Program Files/"+filename,"")]
        with patch.object(c,"run",side_effect=outputs):
            assert c.listener_hint("127.0.0.1:5559")==brand
        print("PASS shared port owner",brand)
        count+=1
    print(count, "offline cases passed")


if __name__ == "__main__":
    assert __debug__, "assertions required"
    regression()
