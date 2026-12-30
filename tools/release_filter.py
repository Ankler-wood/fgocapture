"""Exclude unused demonstration credentials and associated options from frozen builds."""
from pathlib import Path
import re

def sanitize(analysis):
    root = Path("build/release-modules").resolve()
    modules = {"mitmproxy.certs", "mitmproxy.addons.tlsconfig", "mitmproxy.tools.cmdline"}
    replacements = {}
    for name, filename, kind in analysis.pure:
        if name not in modules:
            continue
        src = Path(filename).read_text("utf8")
        def remove(start, end):
            nonlocal src
            first = src.index(start)
            src = src[:first] + src[src.index(end, first):]
        # Fail closed if the pinned upstream layout changes.
        if name == "mitmproxy.certs":
            remove("# Compromised eMudhra", "class Cert(")
        elif name == "mitmproxy.addons.tlsconfig":
            remove("# Hosts that serve OCSP and CRL responses for the eMudhra", "def _default_ciphers(")
            remove('        loader.add_option(\n            "emudhra",', "    def tls_clienthello(")
            remove('            or "emudhra" in updated', "        ):")
            remove("            if ctx.options.emudhra or", "            if self.certstore.default_ca.has_expired()")
            remove("        # Block OCSP and CRL lookups for the eMudhra", "def _ip_or_dns_name(")
        else:
            src = "".join(line for line in src.splitlines(True) if "emudhra" not in line.lower())
        if "emudhra" in src.lower() or re.search(r"-----BEGIN .*PRIVATE KEY-----",src):
            raise ValueError(name)
        dest = root / (name.replace(".","/")+".py")
        dest.parent.mkdir(parents=True,exist_ok=True)
        compile(src,name,"exec")
        dest.write_text(src,encoding="utf8",newline="\n")
        replacements[name] = str(dest)
    if set(replacements)!=modules:
        raise ValueError("Unexpected engine module set")
    # New TOC avoids PyInstaller reusing code objects from the original analysis.
    analysis.pure = [(n,replacements.get(n,f),k) for n,f,k in analysis.pure]
    analysis.datas = [(n,replacements.get(n[:-3].replace("\\",".").replace("/","."),f)
                       if n.endswith(".py") else f,k) for n,f,k in analysis.datas]

def audit(bundle):
    from PyInstaller.archive.readers import CArchiveReader
    def inspect(name,data):
        if b"emudhra_chain_pem" in data.lower() or re.search(
                rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----\s+[A-Za-z0-9+/]{28}",data):
            raise ValueError("Disallowed credential material in "+name)
    for p in bundle.rglob("*"):
        if p.is_file():
            inspect(p.name,p.read_bytes())
    exe=CArchiveReader(str(bundle/"FGOCapture.exe"))
    count=0
    for name in exe.toc:
        inspect(name,exe.extract(name))
        if name.endswith(".pyz"):
            lib=exe.open_embedded_archive(name)
            for module in lib.toc:
                if module.split(".")[0]=="PyInstaller" or module.startswith(("mitmproxy_rs._pyinstaller","mitmproxy.utils.pyinstaller")):
                    raise ValueError("Build-only code leaked into payload: " + module)
                inspect(module,lib.extract(module,raw=True) or b"")
                count+=1
    if not count:
        raise ValueError("Missing code archive")
    print("Inspected frozen modules",count)
