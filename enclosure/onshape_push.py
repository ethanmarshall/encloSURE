"""The box in Onshape through its REST API: send a box (a new document with the feature inserted and
built), update that same document when the box changes, and read an enclosure from a Part Studio.

Two ways to sign in:

- Each person's own Onshape account (OAuth). With ONSHAPE_CLIENT_ID and ONSHAPE_CLIENT_SECRET set
  (an OAuth application registered in Onshape's Developer Portal), every visitor connects their own
  account and their boxes go to their documents. The server keeps no accounts: each person's tokens
  live in an encrypted cookie in their browser. With OAuth set up, the API keys below are not used
  by the web page, so nobody's box lands in the server owner's account.
- The server's own API keys (Onshape: My account > Developer > API keys) in ONSHAPE_ACCESS_KEY and
  ONSHAPE_SECRET_KEY. Every document is made in that one account; fine for a private server, and
  what the command line uses.
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("ONSHAPE_URL", "https://cad.onshape.com")
OAUTH = os.environ.get("ONSHAPE_OAUTH_URL", "https://oauth.onshape.com")


class NeedLogin(RuntimeError):
    """The visitor has to connect their Onshape account first (or again)."""


class Conn:
    """Who the Onshape calls are made as: one person's OAuth token, or (token None) the server's API keys.
    A refreshed token is kept here, with `changed` set, so the caller can store it again."""

    def __init__(self, token: dict | None = None):
        self.token = token
        self.changed = False

    @property
    def oauth(self) -> bool:
        return self.token is not None


def keys_configured() -> bool:
    return bool(os.environ.get("ONSHAPE_ACCESS_KEY") and os.environ.get("ONSHAPE_SECRET_KEY"))


def oauth_configured() -> bool:
    return bool(os.environ.get("ONSHAPE_CLIENT_ID") and os.environ.get("ONSHAPE_CLIENT_SECRET"))


def enabled() -> bool:
    return oauth_configured() or keys_configured()


def mode() -> str:
    """'oauth' (each visitor's own account), 'keys' (the server's account) or 'off'."""
    return "oauth" if oauth_configured() else "keys" if keys_configured() else "off"


def _resolve(conn: Conn | None) -> Conn:
    if conn is not None:
        return conn
    if not keys_configured():
        raise RuntimeError("set ONSHAPE_ACCESS_KEY and ONSHAPE_SECRET_KEY (or connect an Onshape account) to use Onshape")
    return Conn()


# ---- OAuth ----

def authorize_url(redirect_uri: str, state: str) -> str:
    q = urllib.parse.urlencode({"response_type": "code", "client_id": os.environ["ONSHAPE_CLIENT_ID"],
                                "redirect_uri": redirect_uri, "state": state})
    return f"{OAUTH}/oauth/authorize?{q}"


def _token_request(fields: dict) -> dict:
    fields = {**fields, "client_id": os.environ["ONSHAPE_CLIENT_ID"], "client_secret": os.environ["ONSHAPE_CLIENT_SECRET"]}
    req = urllib.request.Request(f"{OAUTH}/oauth/token", data=urllib.parse.urlencode(fields).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            tok = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise NeedLogin(f"Onshape sign-in failed ({e.code}): {e.read().decode(errors='replace')[:200]}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"could not reach Onshape: {e.reason}") from None
    if not tok.get("access_token"):
        raise NeedLogin("Onshape sign-in returned no token")
    return {"access_token": tok["access_token"], "refresh_token": tok.get("refresh_token", fields.get("refresh_token", "")),
            "expires_at": int(time.time()) + int(tok.get("expires_in") or 3600)}


def exchange(code: str, redirect_uri: str) -> dict:
    """The tokens for the code Onshape sent back after the person allowed EncloSURE."""
    return _token_request({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri})


def refresh(conn: Conn) -> None:
    if not conn.token or not conn.token.get("refresh_token"):
        raise NeedLogin("connect your Onshape account first (Connect your Onshape account, next to Send to Onshape)")
    conn.token = _token_request({"grant_type": "refresh_token", "refresh_token": conn.token["refresh_token"]})
    conn.changed = True


def whoami(conn: Conn) -> str:
    """The connected person's name, for the page; empty if Onshape does not say."""
    try:
        info = _call("GET", "/api/users/sessioninfo", conn=conn)
        return str(info.get("name") or info.get("email") or "")
    except RuntimeError:
        return ""


# ---- requests ----

def _signed_headers(method: str, path: str, query: str = "", ctype: str = "application/json") -> dict:
    """Onshape's request signing for API keys: an HMAC-SHA256 of the method, a nonce, the date, the
    content type, the path and the query, lowercased, keyed with the secret key."""
    import email.utils
    import hashlib
    import hmac
    import secrets
    import string
    key, secret = os.environ["ONSHAPE_ACCESS_KEY"], os.environ["ONSHAPE_SECRET_KEY"]
    nonce = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(25))
    date = email.utils.formatdate(usegmt=True)
    text = f"{method}\n{nonce}\n{date}\n{ctype}\n{path}\n{query}\n".lower()
    sig = base64.b64encode(hmac.new(secret.encode(), text.encode(), hashlib.sha256).digest()).decode()
    return {"Date": date, "On-Nonce": nonce, "Content-Type": ctype, "Accept": "application/json",
            "Authorization": f"On {key}:HmacSHA256:{sig}"}


def _headers(conn: Conn, method: str, path: str, query: str, ctype: str) -> dict:
    if conn.oauth:
        if conn.token.get("expires_at", 0) < time.time() + 60:
            refresh(conn)
        return {"Content-Type": ctype, "Accept": "application/json", "Authorization": f"Bearer {conn.token['access_token']}"}
    return _signed_headers(method, path, query, ctype)


def _request(method: str, path: str, data: bytes | None, ctype: str, conn: Conn | None, timeout: int = 120) -> bytes:
    conn = _resolve(conn)
    bare, _, query = path.partition("?")
    for attempt in (1, 2):
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=_headers(conn, method, bare, query, ctype))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401 and conn.oauth and attempt == 1:
                refresh(conn)  # expired or revoked: one refresh, then try again
                continue
            detail = e.read().decode(errors="replace")[:300]
            if e.code == 401 and conn.oauth:
                raise NeedLogin("Onshape no longer accepts the connection: connect your account again") from None
            raise RuntimeError(f"Onshape said {e.code} to {method} {bare}: {detail}") from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"could not reach Onshape: {e.reason}") from None
    raise RuntimeError("unreachable")


def _call(method: str, path: str, body: dict | None = None, raw: bool = False, conn: Conn | None = None):
    data = json.dumps(body).encode() if body is not None else None
    out = _request(method, path, data, "application/json", conn)
    if raw:
        return out
    text = out.decode()
    return json.loads(text) if text else {}


def _write_studio(did: str, wid: str, eid: str, text: str, conn: Conn) -> str:
    """Put the feature's text in the Feature Studio; return the studio's new microversion."""
    current = _call("GET", f"/api/featurestudios/d/{did}/w/{wid}/e/{eid}", conn=conn)
    r = _call("POST", f"/api/featurestudios/d/{did}/w/{wid}/e/{eid}", conn=conn, body={
        "contents": text,
        "serializationVersion": current.get("serializationVersion", "1.1.23"),
        "sourceMicroversion": current.get("sourceMicroversion", ""),
        "rejectMicroversionSkew": False,
    })
    els = {e["id"]: e for e in _call("GET", f"/api/documents/d/{did}/w/{wid}/elements", conn=conn)}
    return els[eid]["microversionId"] if eid in els else r.get("microversionSkew", "")


def _feature(fs_eid: str, mv: str, fid: str | None = None) -> dict:
    f = {"btType": "BTMFeature-134", "featureType": "enclosureBox", "name": "EncloSURE Box",
         "namespace": f"e{fs_eid}::m{mv}", "parameters": [], "returnAfterSubfeatures": False, "suppressed": False}
    if fid:
        f["featureId"] = fid
    return {"btType": "BTFeatureDefinitionCall-1406", "feature": f}


def _links(ids: dict) -> dict:
    d, w = ids["did"], ids["wid"]
    return {"document": f"{BASE}/documents/{d}/w/{w}/e/{ids['partstudio']}",
            "feature_studio": f"{BASE}/documents/{d}/w/{w}/e/{ids['studio']}"}


def push(feature_text: str, name: str = "EncloSURE box", conn: Conn | None = None) -> dict:
    """A new document: the feature's Feature Studio, and the feature inserted in its Part Studio
    (the Base and Lid built, with the settings as its defaults). Returns the ids for update()."""
    conn = _resolve(conn)
    doc = _call("POST", "/api/documents", {"name": name[:100]}, conn=conn)
    did, wid = doc["id"], doc["defaultWorkspace"]["id"]
    eid = _call("POST", f"/api/featurestudios/d/{did}/w/{wid}", {"name": "EncloSURE Box"}, conn=conn)["id"]
    mv = _write_studio(did, wid, eid, feature_text, conn)
    studios = [e for e in _call("GET", f"/api/documents/d/{did}/w/{wid}/elements", conn=conn) if e.get("elementType") == "PARTSTUDIO"]
    ps = studios[0]["id"] if studios else _call("POST", f"/api/partstudios/d/{did}/w/{wid}", {"name": "Enclosure"}, conn=conn)["id"]
    r = _call("POST", f"/api/v9/partstudios/d/{did}/w/{wid}/e/{ps}/features", _feature(eid, mv), conn=conn)
    ids = {"did": did, "wid": wid, "studio": eid, "partstudio": ps, "feature": r["feature"]["featureId"]}
    status = (r.get("featureState") or {}).get("featureStatus", "OK")
    return {"ids": ids, **_links(ids), "status": status,
            "next": "open the document: the box is in its Part Studio; double-click EncloSURE Box to change it"}


def update(ids: dict, feature_text: str, conn: Conn | None = None) -> dict:
    """Change the box in a document push() made: the Feature Studio gets the new settings and the
    Part Studio's EncloSURE Box takes them (its dialog values reset to them). Your own features
    after it stay. If the feature was deleted there, it is inserted again."""
    conn = _resolve(conn)
    did, wid, eid, ps = ids["did"], ids["wid"], ids["studio"], ids["partstudio"]
    for k in ("did", "wid", "studio", "partstudio"):
        if not str(ids.get(k, "")).isalnum():
            raise ValueError("not an EncloSURE Onshape document")
    mv = _write_studio(did, wid, eid, feature_text, conn)
    base = f"/api/v9/partstudios/d/{did}/w/{wid}/e/{ps}"
    feats = _call("GET", base + "/features", conn=conn)["features"]
    mine = next((f for f in feats if f.get("featureType") == "enclosureBox" and f["featureId"] == ids.get("feature")), None) \
        or next((f for f in feats if f.get("featureType") == "enclosureBox"), None)
    if mine is None:
        r = _call("POST", base + "/features", _feature(eid, mv), conn=conn)
    else:
        r = _call("POST", base + f"/features/featureid/{mine['featureId']}", _feature(eid, mv, mine["featureId"]), conn=conn)
    ids = {**ids, "feature": r["feature"]["featureId"]}
    status = (r.get("featureState") or {}).get("featureStatus", "OK")
    return {"ids": ids, **_links(ids), "status": status}


def _multipart(fields: dict, file_field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    import uuid
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def push_step(data: bytes, filename: str, name: str, conn: Conn | None = None) -> dict:
    """A new document with a STEP file imported into a Part Studio (Onshape translates it)."""
    conn = _resolve(conn)
    doc = _call("POST", "/api/documents", {"name": name[:100]}, conn=conn)
    did, wid = doc["id"], doc["defaultWorkspace"]["id"]
    body, ctype = _multipart({"encodedFilename": filename, "translate": "true", "storeInDocument": "false",
                              "flattenAssemblies": "true", "formatName": "STEP"}, "file", filename, data)
    up = json.loads(_request("POST", f"/api/blobelements/d/{did}/w/{wid}", body, ctype, conn).decode() or "{}")
    tid = up.get("translationId")
    ps = None
    if tid:
        for _ in range(60):
            st = _call("GET", f"/api/translations/{tid}", conn=conn)
            if st.get("requestState") != "ACTIVE":
                break
            time.sleep(2)
        if st.get("requestState") != "DONE":
            raise RuntimeError(f"Onshape could not import the STEP: {st.get('failureReason') or st.get('requestState')}")
        ps = (st.get("resultElementIds") or [None])[0]
    if not ps:
        studios = [e for e in _call("GET", f"/api/documents/d/{did}/w/{wid}/elements", conn=conn) if e.get("elementType") == "PARTSTUDIO"]
        ps = studios[-1]["id"] if studios else up.get("id")
    return {"document": f"{BASE}/documents/{did}/w/{wid}/e/{ps}", "ids": {"did": did, "wid": wid, "element": ps}}


def parse_link(url: str) -> tuple[str, str, str, str]:
    """(document, w/v/m, its id, element) from an Onshape link to a Part Studio."""
    import re
    m = re.search(r"/documents/([0-9a-f]{24})/([wvm])/([0-9a-f]{24})/e/([0-9a-f]{24})", url)
    if not m:
        raise ValueError("paste a link to a Part Studio: cad.onshape.com/documents/.../w/.../e/...")
    return m.group(1), m.group(2), m.group(3), m.group(4)


def export_step(url: str, out, conn: Conn | None = None) -> str:
    """The Part Studio as a STEP file (Onshape translates it), saved to *out*."""
    from pathlib import Path
    conn = _resolve(conn)
    did, wvm, wvmid, eid = parse_link(url)
    t = _call("POST", f"/api/v9/partstudios/d/{did}/{wvm}/{wvmid}/e/{eid}/translations",
              {"formatName": "STEP", "storeInDocument": False, "translate": True}, conn=conn)
    for _ in range(90):
        st = _call("GET", f"/api/v9/translations/{t['id']}", conn=conn)
        if st["requestState"] != "ACTIVE":
            break
        time.sleep(2)
    if st["requestState"] != "DONE":
        raise RuntimeError(f"Onshape could not export the Part Studio: {st.get('failureReason') or st['requestState']}")
    data = _call("GET", f"/api/v9/documents/d/{did}/externaldata/{st['resultExternalDataIds'][0]}", raw=True, conn=conn)
    Path(out).write_bytes(data)
    return str(out)
