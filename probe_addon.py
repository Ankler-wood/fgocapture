"""Private, synthetic health response. No upstream, flow export, game hooks or data logging."""
import os
from mitmproxy import http

TOKEN = os.environ["FGO_TEST_TOKEN"]


def http_connect(flow):
    flow.response = http.Response.make(403)


def requestheaders(flow):
    req = flow.request
    if (req.method == "GET" and req.scheme == "http" and req.host == "fgocapture.invalid"
            and req.port == 80 and req.path == "/" + TOKEN):
        flow.response = http.Response.make(204, b"", {"X-Probe": TOKEN})
    elif (os.environ.get("FGO_TEST_WEB") == "1" and req.method == "HEAD"
          and req.url == "http://www.msftconnecttest.com/connecttest.txt"
          and req.headers.get("X-Test") == TOKEN and not req.headers.get("Transfer-Encoding")
          and not req.headers.get("Content-Length")):
        req.headers.clear()
        req.headers["Host"] = "www.msftconnecttest.com"
        req.headers["Connection"] = "close"
        flow.metadata["test-web"] = True
    else:
        flow.response = http.Response.make(403)


def response(flow):
    if flow.metadata.get("test-web"):
        flow.response.headers.clear()
        flow.response.headers["Connection"] = "close"
        flow.response.headers["X-Probe"] = TOKEN
