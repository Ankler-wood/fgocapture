"""Synthetic multi-instance topology and stub replies."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
import capture as c
import instances as i

def addr(n): return "127.0.0.1:"+str(n)
rows=[(0,9901,18001,5555),(1,9902,18002,5557),(2,9903,18003,5559),(4,9904,18004,5563)]
procs="\n".join(f"{pid} 1234 {n}" for n,pid,_,_ in rows)
states=dict.fromkeys([addr(x) for x in (18001,18002,18003,18004,5555,5557,5559,7555)]+
                     ["emulator-"+str(x) for x in (5554,5556,5558,5562)],"device")
def listener(port,pid): return f"TCP {addr(port)} 0.0.0.0:0 LISTENING {pid}\n"
def link(p,pid,client):
    return (f"TCP {addr(client)} {addr(p)} ESTABLISHED 9905\n"
            f"TCP {addr(p)} {addr(client)} ESTABLISHED {pid}\n")
tcp=listener(5037,9905)
for n,pid,p,q in rows:
    tcp+=listener(p,pid)+listener(q,pid)+link(p,pid,4000+n)+link(q,pid,4100+n)
    if n!=4:
        tcp+=listener(7555,pid)+link(q,pid,4200+n)
tcp+=link(7555,9903,4242)

def legacy(s):
    return [k for k in s if not k.startswith("127.") or "emulator-"+str(i.endpoint(k)-1) not in s]

def replay():
    def fence(event,args):
        if event.startswith(("subprocess.","socket.","os.system","os.startfile")):
            raise AssertionError(event)
    sys.addaudithook(fence)
    early=dict(states)
    del early["emulator-5562"]
    assert [len(legacy(s)) for s in (early,states)]==[8,9]
    for label,s in [("early hypothesis",early),("full",states),("reverse",dict(reversed(list(states.items()))))]:
        routes,b=i.resolve(s,tcp,procs,5037)
        assert [(r.serial,r.number) for r in routes]==[(addr(p),str(n)) for n,_,p,_ in rows]
        assert set(b)=={addr(7555)}
        print("PASS",label,len(s),"addresses ->",len(routes),"instances",[(r.number,len(r.aliases)) for r in routes])
    assert not i.resolve(states,tcp,"",5037)[0]
    assert not i.resolve(states,tcp,procs,5048)[0]
    assert not i.resolve(states,"",procs,5037)[0]
    assert not i.resolve({addr(7555):"device"},tcp,procs,5037)[0]
    collision=i.resolve(states,tcp,procs.replace("9902 1234 1","9902 1234 0"),5037)
    assert [r.number for r in collision[0]]==["2","4"]
    assert len(collision[1])==7
    changed=i.resolve(states,tcp,procs.replace("9901 1234","9901 4567"),5037)
    assert changed[0][0].binding!=routes[0].binding
    # A proxy/forwarder on the adjacent port cannot borrow a real VM's identity.
    assert not i.resolve({"emulator-5554":"device"},tcp.replace("ESTABLISHED 9901","ESTABLISHED 9999"),procs,5037)[0]
    for single in (addr(18002),"emulator-5556",addr(5557)):
        r,b=i.resolve({single:"device"},tcp,procs,5037)
        assert not b and r[0].number=="1"
    print("PASS missing ownership, different server, shared-only, conflicting index, PID reuse, wrong peer, single transports")

    from selftest_compat import Fixture
    class Lab(Fixture):
        def __call__(self,*a,**kw):
            reply=super().__call__(*a,**kw)
            if a==("devices",):
                reply.stdout+=addr(18002)+"\tdevice\n"
            if a[0]=="-s" and a[1]==addr(18002) and a[3:] == ("pm list packages",):
                reply.stdout+="package:com.aniplex.fategrandorder\n"
            return reply
    stub=Lab({s:"ready" for s in states})
    args=c.argparse.Namespace(serial=None,only=None,map=None,launch=False,port_base=8081)
    cap=c.Capture(args)
    cap._adb=lambda:stub
    snapshots=[tcp,procs]
    with patch.object(i,"snapshot",lambda run:snapshots),patch.object(i,"server_port",lambda:5037),\
         patch.object(c.time,"sleep",lambda _:None),patch.object(c,"free_port",lambda x:x),\
         patch.object(c,"open_ports",lambda ports:[]):
        for k in range(3):
            stub.events.clear()
            result=cap.scan()
            assert len(result)==4 and all(r.ready for r in result)
            assert len([e for e in stub.events if "pm list packages" in e])==4
            assert [d.number for d in cap.devices]==list("0124")
            assert len(cap.devices[1].choices)==2
        print("PASS 3 refresh cycles, repeated serial, identical model/SDK/channel, one identify per VM, two packages")
        stub.scene[addr(18003)]="offline"
        stub.scene["lost"]="offline"
        result=cap.scan()
        assert len(result)==5 and sum(r.device.counted for r in result)==4
        assert result[2].device.serial!=addr(18003) and result[-1].status=="未连接"
        args.serial=[addr(18002)]
        args.only="bilibili"
        cap.discover()
        assert len(cap.devices)==1 and cap.devices[0].pkg=="com.bilibili.fatego"
        args.only="jp"
        cap.discover()
        assert cap.devices[0].pkg=="com.aniplex.fategrandorder"
        args.only=None
        args.map="emulator-5556=bilibili"
        cap.discover()
        assert cap.devices[0].key=="bilibili" and cap.devices[0].pkg=="com.bilibili.fatego"
        cap._revalidate(cap.devices)
        snapshots[1]=procs.replace("9902 1234","9902 9000")
        try: cap._revalidate(cap.devices)
        except RuntimeError: pass
        else: raise AssertionError("process changed")
        for requested in [[addr(18002),"emulator-5556"],[addr(18002)]*2,[addr(7555)],[addr(18003)]]:
            args.serial=requested
            stub.events.clear()
            try: cap.discover()
            except RuntimeError: pass
            else: raise AssertionError(requested)
            assert stub.events==[("devices",)]
        assert not stub.denied
        print("PASS offline fallback and orphan, CLI channel selection and alias mapping, restart, duplicate aliases, ambiguous or offline selection blocked before shell")
if __name__=="__main__":
    replay()
