"""A minimal Onshape REST client (API keys from the environment or a .env file, HTTP Basic auth).

Only the calls the builder needs. The keys are read from the project's .env file
(ONSHAPE_ACCESS_KEY, ONSHAPE_SECRET_KEY); keep it out of git. ONSHAPE_ENV_FILE picks another file. They're never printed.
"""

import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://cad.onshape.com/api/v10"
ENV = Path(os.environ.get("ONSHAPE_ENV_FILE", ".env"))


class OnshapeError(RuntimeError):
    pass


def _auth_header():
    env = dict(os.environ)
    for line in (ENV.read_text().splitlines() if ENV.exists() else []):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    token = base64.b64encode(f"{env['ONSHAPE_ACCESS_KEY']}:{env['ONSHAPE_SECRET_KEY']}".encode()).decode()
    return f"Basic {token}"


_AUTH = None

# Every call is counted and logged, and a run stops before it passes the budget.
# Set ONSHAPE_MAX_CALLS to change it; ONSHAPE_DRY_RUN=1 makes any call an error.
LOG = Path(os.environ.get("ONSHAPE_CALL_LOG", ".onshape_calls.log"))
MAX_CALLS = int(os.environ.get("ONSHAPE_MAX_CALLS", "40"))
DRY_RUN = os.environ.get("ONSHAPE_DRY_RUN") == "1"
calls = 0


def _count(method, path):
    global calls
    if DRY_RUN:
        raise OnshapeError(f"dry run: would call {method} {path}")
    if calls >= MAX_CALLS:
        raise OnshapeError(f"call budget of {MAX_CALLS} reached (set ONSHAPE_MAX_CALLS to raise it)")
    calls += 1
    with LOG.open("a") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {method} {path}\n")


def call(method, path, body=None, query=""):
    """Call the API and return the decoded JSON (or None for an empty reply)."""
    global _AUTH
    if _AUTH is None:
        _AUTH = _auth_header()
    _count(method, path)
    url = f"{BASE}{path}{('?' + query) if query else ''}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": _AUTH,
        "Accept": "application/json;charset=UTF-8; qs=0.09",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raise OnshapeError(f"{method} {path} -> HTTP {e.code}: {e.read()[:2000].decode(errors='replace')}") from None


def download(path):
    """GET a binary resource (follows redirects) and return the bytes."""
    global _AUTH
    _count("GET", path)
    if _AUTH is None:
        _AUTH = _auth_header()
    req = urllib.request.Request(f"{BASE}{path}", headers={"Authorization": _AUTH,
                                                         "Accept": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def export_step(did, wid, eid, out_path):
    """Translate the Part Studio to STEP (one file, every part) and save it."""
    import time
    t = call("POST", f"/partstudios/d/{did}/w/{wid}/e/{eid}/translations",
             {"formatName": "STEP", "storeInDocument": False, "flattenAssemblies": False})
    for _ in range(120):
        t = call("GET", f"/translations/{t['id']}")
        if t["requestState"] != "ACTIVE":
            break
        time.sleep(2)
    if t["requestState"] != "DONE":
        raise OnshapeError(f"STEP export {t['requestState']}: {t.get('failureReason')}")
    Path(out_path).write_bytes(download(f"/documents/d/{did}/externaldata/{t['resultExternalDataIds'][0]}"))


def create_document(name):
    d = call("POST", "/documents", {"name": name, "isPublic": False})
    did, wid = d["id"], d["defaultWorkspace"]["id"]
    elements = call("GET", f"/documents/d/{did}/w/{wid}/elements")
    eid = next(e["id"] for e in elements if e["elementType"] == "PARTSTUDIO")
    return did, wid, eid


def studio_path(did, wid, eid):
    return f"/partstudios/d/{did}/w/{wid}/e/{eid}"


def add_feature(ps, feature):
    """Add a feature; return (featureId, state) and raise if Onshape reports an error."""
    r = call("POST", f"{ps}/features", {"feature": feature})
    fid = r["feature"]["featureId"]
    state = r.get("featureState", {}).get("featureStatus", "?")
    return fid, state, r


def features(ps):
    return call("GET", f"{ps}/features")


def update_feature(ps, fid, feature, serialization_version):
    """Replace one feature's definition in place; return the reply."""
    return call("POST", f"{ps}/features/featureid/{fid}",
                {"feature": dict(feature, featureId=fid), "serializationVersion": serialization_version})


def delete_feature(ps, fid):
    return call("DELETE", f"{ps}/features/featureid/{fid}")


def url_of(did, wid, eid):
    return f"https://cad.onshape.com/documents/{did}/w/{wid}/e/{eid}"
