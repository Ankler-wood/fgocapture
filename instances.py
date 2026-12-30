"""Map local transports to live, per-VM Windows processes. No device calls."""
import os
from pathlib import Path
import re
from collections import defaultdict
from dataclasses import dataclass


def endpoint(serial):
    m = re.fullmatch(r"(127\.0\.0\.1:|localhost:|emulator-)(\d{1,5})", serial)
    return int(m[2]) + int(m[1] == "emulator-") if m else None


@dataclass(frozen=True)
class Route:
    serial: str
    aliases: tuple
    binding: tuple = ()
    number: str = ""


# Only the VM identifier is emitted, never full command lines.
PROCESS_QUERY = r"""
$ErrorActionPreference='Stop'
Get-CimInstance Win32_Process -Filter "Name='MuMuVMMHeadless.exe' OR Name='MuMuNxDevice.exe'" | ForEach-Object {
    $flag=if ($_.Name -eq 'MuMuNxDevice.exe') {'vm'} else {'comment'}
    $m=[regex]::Matches($_.CommandLine,('(?:^|\s)--'+$flag+'\s+"?MuMuPlayer-[0-9.]+-(\d{1,6})"?(?=\s|$)'))
    if ($m.Count -eq 1 -and $_.CreationDate -and $_.ExecutablePath -and
        [IO.Path]::GetFileName($_.ExecutablePath) -eq $_.Name) {
        "$($_.ProcessId) $($_.CreationDate.Ticks) $($m[0].Groups[1].Value)"
    }
}
"""


def snapshot(run):
    if os.name != "nt":
        return "", ""
    system = Path(os.environ["SystemRoot"]) / "System32"
    procs = run([str(system/"WindowsPowerShell/v1.0/powershell.exe"),
                 "-NoProfile", "-NonInteractive", "-Command", PROCESS_QUERY], timeout=7)
    tcp = run([str(system/"netstat.exe"), "-ano", "-p", "tcp"], timeout=5)
    return (tcp.stdout if not tcp.returncode else "", procs.stdout if not procs.returncode else "")


def server_port():
    spec = os.environ.get("ADB_SERVER_SOCKET")
    if spec:
        match = re.fullmatch(r"tcp:(?:(?:127\.0\.0\.1|localhost):)?(\d{1,5})",spec)
        return int(match[1]) if match else None
    if os.environ.get("ANDROID_ADB_SERVER_ADDRESS","") not in ("","localhost","127.0.0.1"):
        return None
    value = os.environ.get("ANDROID_ADB_SERVER_PORT","5037")
    return int(value) if re.fullmatch(r"\d{1,5}",value) else None


def resolve(states, tcp, procs, server):
    """A shared listener is never a target, even if its current peer is known."""
    owners = defaultdict(set)
    peers = {}
    for line in tcp.splitlines():
        t = line.split()
        if len(t)!=5 or t[0]!="TCP" or not t[4].isdigit():
            continue
        match = re.fullmatch(r"(127\.0\.0\.1|0\.0\.0\.0):(\d+)", t[1])
        if not match:
            continue
        if t[2]=="0.0.0.0:0":
            owners[int(match[2])].add(int(t[4]))
        elif t[3]=="ESTABLISHED" and t[2].startswith("127.0.0.1:"):
            peers[t[1],t[2]]=int(t[4])
    active = defaultdict(set)
    if server and len(owners[server])==1:
        for (client,remote),pid in peers.items():
            if pid in owners[server] and (remote,client) in peers:
                active[endpoint(remote)].add(peers[remote,client])
    vm = {}
    for line in procs.splitlines():
        m = re.fullmatch(r"(\d+) (\d+) (\d{1,6})",line.strip())
        if m:
            vm[int(m[1])] = (int(m[1]),int(m[2]),str(int(m[3])))
    groups = defaultdict(list)
    blocked = {}
    local = [s for s in states if endpoint(s) is not None and states[s]=="device"]
    for serial,state in states.items():
        port = endpoint(serial)
        if port is None:
            groups[("serial",serial)].append(serial)
            continue
        pids = owners[port]
        if len(pids)>1:
            blocked[serial]="多个进程共享该端口"
            continue
        pid = next(iter(pids),None)
        if pid in vm and (state!="device" or active[port]=={pid}):
            groups[vm[pid]].append(serial)
        elif state!="device":
            groups[("serial",serial)].append(serial)
        elif pid is not None and active[port]=={pid} and len(local)==1 and pid not in vm:
            groups[("endpoint",serial,pid)].append(serial)
        else:
            blocked[serial]="无法核实独立的本机实例"
    result=[]
    repeated={key[2] for key in groups if isinstance(key[0],int)
              and sum(isinstance(k[0],int) and k[2]==key[2] for k in groups)>1}
    for binding,aliases in groups.items():
        # Prefer direct local addresses. Numbering comes exclusively from the VM process.
        aliases.sort(key=lambda s:(states[s]!="device",s.startswith("emulator-"),-(endpoint(s) or 0),s))
        number = binding[2] if isinstance(binding[0],int) else ""
        if number in repeated:
            blocked.update(dict.fromkeys(aliases,"实例编号对应多个运行进程"))
            continue
        result.append(Route(aliases[0],tuple(aliases),binding,number))
    result.sort(key=lambda r:int(r.number) if r.number else 10**8)
    return result,blocked


def inventory(states,run):
    if not any(endpoint(s) is not None for s in states):
        return [Route(s,(s,),("serial",s)) for s in states],{}
    tcp,procs=snapshot(run)
    return resolve(states,tcp,procs,server_port())
