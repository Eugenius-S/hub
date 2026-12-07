"""Firebase Cloud Messaging (HTTP v1) for hub-connect's pushes to Android phones (spec d3121692 §3.7, §5.3).

The service account's key (the JSON Google gives, HUB_CONNECT_FCM — the text, or HUB_CONNECT_FCM_FILE — a file) signs a
short JWT (RS256) that Google's token endpoint exchanges for an access token of an hour; it is kept and renewed a
minute before it ends. A push is a data message — the app's own code shows it after opening the sealed block `h`:
nothing readable goes to Google. `collapse` replaces an earlier push of the same reason on the phone; `expires` is
how long Google keeps an alert while the phone is offline (a clear is not kept).
"""
import base64
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SEND = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
TIMEOUT = 10


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class Fcm:
    def __init__(self, account, opener=urllib.request.urlopen, clock=time.time):
        self.account = account
        self.project = account["project_id"]
        self.opener, self.clock = opener, clock
        self.lock = threading.Lock()
        self.token, self.until = None, 0

    @classmethod
    def from_env(cls, env=os.environ):
        raw = env.get("HUB_CONNECT_FCM")
        if not raw and env.get("HUB_CONNECT_FCM_FILE"):
            with open(env["HUB_CONNECT_FCM_FILE"], encoding="utf-8") as f:
                raw = f.read()
        if not raw:
            return None
        account = json.loads(raw)
        for k in ("project_id", "client_email", "private_key", "token_uri"):
            if not account.get(k):
                raise ValueError(f"the FCM service account has no {k}")
        return cls(account)

    def assertion(self, now):
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        head = b64e(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
        claims = b64e(json.dumps({"iss": self.account["client_email"], "scope": SCOPE, "aud": self.account["token_uri"],
                                  "iat": int(now), "exp": int(now) + 3600}, separators=(",", ":")).encode())
        key = serialization.load_pem_private_key(self.account["private_key"].encode(), None)
        sig = key.sign(f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{head}.{claims}.{b64e(sig)}"

    def access(self):
        with self.lock:
            now = self.clock()
            if self.token and now < self.until - 60:
                return self.token
            body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                           "assertion": self.assertion(now)}).encode()
            req = urllib.request.Request(self.account["token_uri"], body,
                                         {"Content-Type": "application/x-www-form-urlencoded"})
            with self.opener(req, timeout=TIMEOUT) as r:
                got = json.loads(r.read())
            self.token, self.until = got["access_token"], now + int(got.get("expires_in") or 3600)
            return self.token

    def message(self, e):
        android = {"priority": "HIGH" if e["kind"] == "alert" else "NORMAL"}
        if e.get("collapse"):
            android["collapse_key"] = e["collapse"]
        left = max(0, int(e.get("expires") or 0) - int(self.clock())) if e["kind"] == "alert" else 0
        android["ttl"] = f"{left}s"
        return {"message": {"token": e["token"], "data": {"h": e["h"], "kind": e["kind"], "v": "1"}, "android": android}}

    def __call__(self, e):
        """-> (status for the hub, code): 200 and None — taken; 410 "unregistered" — the token is no longer valid; 429
        "rate"; 502 "fcm" — anything else on Google's side; 0-like failures of the network — 502 "network"."""
        try:
            req = urllib.request.Request(SEND.format(project=self.project), json.dumps(self.message(e)).encode(),
                                         {"Content-Type": "application/json", "Authorization": f"Bearer {self.access()}"})
            with self.opener(req, timeout=TIMEOUT) as r:
                r.read()
            return 200, None
        except urllib.error.HTTPError as err:
            text = err.read().decode("utf-8", "replace")[:2000]
            if err.code == 404 or "UNREGISTERED" in text:
                return 410, "unregistered"
            if err.code == 400 and "registration token" in text.lower():
                return 410, "unregistered"
            if err.code == 401:
                with self.lock:
                    self.token = None          # the next push asks for a new access token
            if err.code == 429:
                return 429, "rate"
            return 502, "fcm"
        except (OSError, ValueError, KeyError):
            return 502, "network"
