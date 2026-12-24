"""Requests that no honest client sends. Signs exactly what it is told and sends the bytes untouched."""
import datetime, hashlib, hmac, socket
from urllib.parse import quote, urlsplit

EMPTY = hashlib.sha256(b"").hexdigest()


def _mac(key, text):
    return hmac.new(key, text.encode(), hashlib.sha256).digest()


def signing_key(secret, day):
    key = ("AWS4" + secret).encode()
    for part in (day, "us-east-1", "s3", "aws4_request"):
        key = _mac(key, part)
    return key


def now(offset=0):
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=offset)


def canonical_query(query):
    pairs = [p.partition("=")[::2] for p in query.split("&") if p]
    return "&".join(f"{k}={v}" for k, v in sorted(pairs))


def sign(method, url, target, key, headers=(), payload=EMPTY, at=None):
    """The headers of a signed request. `target` is the path and query as they go on the wire."""
    path, _, query = target.partition("?")
    at = at or now()
    stamp, day = at.strftime("%Y%m%dT%H%M%SZ"), at.strftime("%Y%m%d")
    h = {k.lower(): str(v) for k, v in dict(headers).items()}
    h |= {"host": urlsplit(url).netloc, "x-amz-date": stamp, "x-amz-content-sha256": payload}
    names = ";".join(sorted(h))
    text = "\n".join([method, path, canonical_query(query), *(f"{k}:{h[k].strip()}" for k in sorted(h)), "", names, payload])
    scope = f"{day}/us-east-1/s3/aws4_request"
    whole = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(text.encode()).hexdigest()])
    mac = hmac.new(signing_key(key["secret"], day), whole.encode(), hashlib.sha256).hexdigest()
    h["authorization"] = f"AWS4-HMAC-SHA256 Credential={key['access']}/{scope}, SignedHeaders={names}, Signature={mac}"
    return h


def presign(method, url, target, key, seconds=60, at=None, headers=()):
    """The target of a presigned URL. Only `host` and `headers` are signed."""
    path, _, query = target.partition("?")
    at = at or now()
    stamp, day = at.strftime("%Y%m%dT%H%M%SZ"), at.strftime("%Y%m%d")
    scope = f"{day}/us-east-1/s3/aws4_request"
    h = {k.lower(): str(v) for k, v in dict(headers).items()} | {"host": urlsplit(url).netloc}
    names = ";".join(sorted(h))
    extra = (f"X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential={quote(key['access'] + '/' + scope, safe='')}"
             f"&X-Amz-Date={stamp}&X-Amz-Expires={seconds}&X-Amz-SignedHeaders={quote(names, safe='')}")
    query = canonical_query(f"{query}&{extra}" if query else extra)
    text = "\n".join([method, path, query, *(f"{k}:{h[k]}" for k in sorted(h)), "", names, "UNSIGNED-PAYLOAD"])
    whole = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(text.encode()).hexdigest()])
    mac = hmac.new(signing_key(key["secret"], day), whole.encode(), hashlib.sha256).hexdigest()
    return f"{path}?{query}&X-Amz-Signature={mac}"


def chunked(parts, key, headers):
    """A body in signed chunks, for a request signed by `sign` with STREAMING-AWS4-HMAC-SHA256-PAYLOAD."""
    stamp = headers["x-amz-date"]
    scope = f"{stamp[:8]}/us-east-1/s3/aws4_request"
    last = headers["authorization"].rpartition("=")[2]
    out = b""
    for data in [*parts, b""]:
        text = "\n".join(["AWS4-HMAC-SHA256-PAYLOAD", stamp, scope, last, EMPTY, hashlib.sha256(data).hexdigest()])
        last = hmac.new(signing_key(key["secret"], stamp[:8]), text.encode(), hashlib.sha256).hexdigest()
        out += f"{len(data):x};chunk-signature={last}\r\n".encode() + data + b"\r\n"
    return out


class Answer:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    def __repr__(self):
        return f"{self.status} {self.body[:200]!r}"


def _read(sock_file, method):
    line = sock_file.readline()
    if not line:
        return Answer(0, {}, b"")  # closed without a word
    status = int(line.split()[1])
    headers = {}
    while (line := sock_file.readline().rstrip(b"\r\n")):
        name, _, value = line.decode("latin-1").partition(":")
        headers[name.lower()] = value.strip()
    if status == 100:
        return _read(sock_file, method)
    if method == "HEAD" or status in (204, 304):
        return Answer(status, headers, b"")
    if headers.get("transfer-encoding") == "chunked":
        body = b""
        while (n := int(sock_file.readline().split(b";")[0], 16)):
            body += sock_file.read(n)
            sock_file.readline()
        sock_file.readline()
        return Answer(status, headers, body)
    return Answer(status, headers, sock_file.read(int(headers["content-length"])) if "content-length" in headers else sock_file.read())


def raw_bytes(url, data, answers=1, method="GET", timeout=10):
    """Sends these bytes. Returns up to `answers` answers, and stops early if the server closes."""
    at = urlsplit(url)
    out = []
    with socket.create_connection((at.hostname, at.port), timeout) as s:
        s.sendall(data)
        with s.makefile("rb") as f:
            for _ in range(answers):
                try:
                    a = _read(f, method)
                except (TimeoutError, ConnectionError):
                    break
                if not a.status:
                    break
                out.append(a)
    return out


def send(method, url, target, headers=(), body=b""):
    h = {k.lower(): v for k, v in dict(headers).items()}
    h.setdefault("host", urlsplit(url).netloc)
    if body or method in ("PUT", "POST"):
        h.setdefault("content-length", str(len(body)))
    h["connection"] = "close"
    head = f"{method} {target} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n"
    got = raw_bytes(url, head.encode("latin-1") + body, method=method)
    return got[0] if got else Answer(0, {}, b"")


def signed(method, url, target, key, headers=(), body=b"", extra=(), at=None):
    """A correctly signed request. `extra` headers are added after signing."""
    h = sign(method, url, target, key, headers, hashlib.sha256(body).hexdigest(), at)
    return send(method, url, target, h | dict(extra), body)
