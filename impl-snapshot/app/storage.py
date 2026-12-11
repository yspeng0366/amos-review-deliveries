"""Object storage backends for artifacts.

Two implementations behind one interface:
- LocalStorage: filesystem directory (dev/tests, single-node deploys).
- MinioStorage: S3-compatible PUT/GET against MinIO (or any S3 endpoint)
  using AWS Signature V4, implemented on httpx so no extra SDK is needed.
  Credentials come from environment variables at construction time and are
  never logged or stored in the database (only backend name + key are).
"""
import hashlib, hmac, os
from datetime import datetime, timezone
from pathlib import Path
import httpx

class StorageError(Exception):
    pass

class StorageRetryableError(StorageError):
    """Network/5xx: outcome unknown, safe to retry (idempotent ops)."""

class StorageConfigError(StorageError):
    """AccessDenied / missing bucket etc: not auto-recoverable."""

class LocalStorage:
    name = "local"
    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root.resolve())):
            raise StorageError("storage key escapes the storage root")
        return p

    def put(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes:
        p = self._path(key)
        if not p.exists():
            raise StorageError(f"object not found: {key}")
        return p.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def delete(self, key: str) -> None:
        p = self._path(key)
        if p.exists():
            p.unlink()

    # --- P0-C2 streaming interface ---
    def put_stream(self, key, spool_path, size_bytes, sha256):
        import shutil, uuid as _uuid
        p = self._path(key); p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.parent / f".tmp-{_uuid.uuid4().hex}"
        try:
            with open(spool_path, "rb") as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
                dst.flush(); os.fsync(dst.fileno())
            if tmp.stat().st_size != size_bytes:
                raise StorageError("local put_stream size mismatch")
            os.replace(tmp, p)  # atomic; final key invisible before rename
        except BaseException:
            tmp.unlink(missing_ok=True); raise

    def open_read(self, key):
        p = self._path(key)
        if not p.exists():
            raise StorageError(f"object not found: {key}")
        def gen():
            with open(p, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk: break
                    yield chunk
        return gen()

    def list_keys(self, prefix="", cursor=None, limit=500):
        items = []
        if self.root.exists():
            for p in self.root.rglob("*"):
                if not p.is_file() or p.name.startswith(".tmp-"): continue
                key = p.relative_to(self.root).as_posix()
                if prefix and not key.startswith(prefix): continue
                if cursor and key <= cursor: continue
                st = p.stat()
                items.append({"key": key, "size_bytes": st.st_size,
                              "last_modified": datetime.fromtimestamp(st.st_mtime, timezone.utc)})
        items.sort(key=lambda i: i["key"])
        page, rest = items[:limit], items[limit:]
        return page, (page[-1]["key"] if rest and page else None)

    def list_incomplete_multipart(self, prefix="", cursor=None, limit=500):
        return [], None  # no multipart concept locally; tmp files via TTL cleanup

    def abort_multipart(self, key, upload_id):
        return "already_gone"

def _sigv4_headers(method: str, host: str, canonical_uri: str, body: bytes,
                   access_key: str, secret_key: str, region: str = "us-east-1",
                   canonical_query: str = "") -> dict:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()
    headers = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
    signed = ";".join(sorted(headers))
    canonical = "\n".join([method, canonical_uri, canonical_query, "".join(f"{k}:{headers[k]}\n" for k in sorted(headers)), signed, payload_hash])
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    def _h(key, msg):
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()
    k = _h(("AWS4" + secret_key).encode(), date_stamp)
    k = _h(k, region); k = _h(k, "s3"); k = _h(k, "aws4_request")
    signature = hmac.new(k, string_to_sign.encode(), hashlib.sha256).hexdigest()
    headers["Authorization"] = (f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
                                f"SignedHeaders={signed}, Signature={signature}")
    return headers

class MinioStorage:
    name = "minio"
    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str,
                 transport: httpx.BaseTransport | None = None, timeout: float = 30.0):
        self.endpoint = endpoint.rstrip("/")
        self.bucket = bucket
        self._ak, self._sk = access_key, secret_key
        self._transport = transport
        self._timeout = timeout

    @classmethod
    def from_env(cls, transport=None) -> "MinioStorage":
        return cls(endpoint=os.environ["MINIO_ENDPOINT"], bucket=os.environ.get("MINIO_BUCKET", "amos-artifacts"),
                   access_key=os.environ["MINIO_ACCESS_KEY"], secret_key=os.environ["MINIO_SECRET_KEY"],
                   transport=transport)

    def _request(self, method: str, key: str, body: bytes = b"", query: dict | None = None) -> httpx.Response:
        from urllib.parse import urlparse, quote
        host = urlparse(self.endpoint).netloc
        uri = f"/{self.bucket}/{quote(key, safe='/')}" if key else f"/{self.bucket}"
        cq = "&".join(f"{quote(k, safe='')}={quote(str(v), safe='')}"
                      for k, v in sorted((query or {}).items()))
        headers = _sigv4_headers(method, host, uri, body, self._ak, self._sk, canonical_query=cq)
        url = f"{self.endpoint}{uri}" + (f"?{cq}" if cq else "")
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout, follow_redirects=False) as c:
                return c.request(method, url, content=body, headers=headers)
        except httpx.HTTPError as e:
            raise StorageRetryableError(f"minio {method} transport: {type(e).__name__}") from e

    @staticmethod
    def _classify(r, what):
        if r.status_code in (401, 403) or b"NoSuchBucket" in r.content or b"AccessDenied" in r.content:
            raise StorageConfigError(f"minio {what} config: HTTP {r.status_code}")
        if r.status_code >= 500:
            raise StorageRetryableError(f"minio {what}: HTTP {r.status_code}")
        raise StorageError(f"minio {what}: HTTP {r.status_code}")

    def put(self, key: str, data: bytes) -> None:
        r = self._request("PUT", key, data)
        if r.status_code not in (200, 204):
            raise StorageError(f"minio PUT failed: HTTP {r.status_code}")

    def get(self, key: str) -> bytes:
        r = self._request("GET", key)
        if r.status_code == 404:
            raise StorageError(f"object not found: {key}")
        if r.status_code != 200:
            raise StorageError(f"minio GET failed: HTTP {r.status_code}")
        return r.content

    def exists(self, key: str) -> bool:
        r = self._request("HEAD", key)
        return r.status_code == 200

    def delete(self, key: str) -> None:
        r = self._request("DELETE", key)
        if r.status_code not in (200, 204, 404):
            self._classify(r, "DELETE")

    # --- P0-C2 streaming interface (S3 multipart, SigV4 REST) ---
    def put_stream(self, key, spool_path, size_bytes, sha256):
        import re as _re
        r = self._request("POST", key, b"", {"uploads": ""})
        if r.status_code != 200: self._classify(r, "create-multipart")
        m = _re.search(r"<UploadId>([^<]+)</UploadId>", r.text)
        if not m: raise StorageError("minio create-multipart: no UploadId")
        upload_id = m.group(1)
        # test barrier: simulate crash point after multipart creation
        barrier = os.environ.get("AMOS_TEST_MULTIPART_BARRIER_FILE")
        parts = []
        try:
            with open(spool_path, "rb") as f:
                n = 0
                while True:
                    buf = f.read(8 * 1024 * 1024)
                    if not buf: break
                    n += 1
                    pr = self._request("PUT", key, buf,
                                       {"partNumber": str(n), "uploadId": upload_id})
                    if pr.status_code != 200: self._classify(pr, "upload-part")
                    etag = pr.headers.get("ETag", f'"{n}"')
                    parts.append((n, etag))
                    if barrier and n == 1:
                        open(barrier, "w").write(upload_id)
                        import time as _t; _t.sleep(3600)  # killed by test
            if not parts:  # zero-byte never reaches here (422 earlier); guard
                raise StorageError("minio put_stream: empty spool")
            xml = ("<CompleteMultipartUpload>" + "".join(
                f"<Part><PartNumber>{n}</PartNumber><ETag>{e}</ETag></Part>"
                for n, e in parts) + "</CompleteMultipartUpload>").encode()
            cr = self._request("POST", key, xml, {"uploadId": upload_id})
            if cr.status_code != 200 or b"<Error>" in cr.content:
                self._classify(cr, "complete-multipart")
        except BaseException:
            try: self.abort_multipart(key, upload_id)
            except Exception: pass  # recorded by caller; ledger reclaims
            raise
        hr = self._request("HEAD", key)
        if hr.status_code != 200 or int(hr.headers.get("Content-Length", -1)) != size_bytes:
            try: self.delete(key)
            except Exception: pass
            raise StorageError("minio put_stream size mismatch after complete")

    def open_read(self, key):
        from urllib.parse import urlparse, quote
        host = urlparse(self.endpoint).netloc
        uri = f"/{self.bucket}/{quote(key, safe='/')}"
        headers = _sigv4_headers("GET", host, uri, b"", self._ak, self._sk)
        def gen():
            try:
                with httpx.Client(transport=self._transport, timeout=self._timeout,
                                  follow_redirects=False) as c:
                    with c.stream("GET", f"{self.endpoint}{uri}", headers=headers) as r:
                        if r.status_code == 404:
                            raise StorageError(f"object not found: {key}")
                        if r.status_code != 200:
                            r.read(); self._classify(r, "GET")
                        yield from r.iter_bytes(1024 * 1024)
            except httpx.HTTPError as e:
                raise StorageRetryableError(f"minio GET transport: {type(e).__name__}") from e
        return gen()

    def list_keys(self, prefix="", cursor=None, limit=500):
        import re as _re
        q = {"list-type": "2", "prefix": prefix, "max-keys": str(limit)}
        if cursor: q["continuation-token"] = cursor
        r = self._request("GET", "", b"", q)
        if r.status_code != 200: self._classify(r, "list-objects")
        items = []
        for block in _re.findall(r"<Contents>(.*?)</Contents>", r.text, _re.S):
            k = _re.search(r"<Key>([^<]+)</Key>", block)
            s = _re.search(r"<Size>(\d+)</Size>", block)
            lm = _re.search(r"<LastModified>([^<]+)</LastModified>", block)
            if not k: continue
            items.append({"key": k.group(1), "size_bytes": int(s.group(1)) if s else None,
                          "last_modified": _parse_s3_time(lm.group(1)) if lm else None})
        nxt = _re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", r.text)
        truncated = "<IsTruncated>true</IsTruncated>" in r.text
        return items, (nxt.group(1) if truncated and nxt else None)

    def list_incomplete_multipart(self, prefix="", cursor=None, limit=500):
        import re as _re
        q = {"uploads": "", "prefix": prefix, "max-uploads": str(limit)}
        if cursor:
            q["key-marker"], q["upload-id-marker"] = cursor
        r = self._request("GET", "", b"", q)
        if r.status_code != 200: self._classify(r, "list-multipart")
        items = []
        for block in _re.findall(r"<Upload>(.*?)</Upload>", r.text, _re.S):
            k = _re.search(r"<Key>([^<]+)</Key>", block)
            u = _re.search(r"<UploadId>([^<]+)</UploadId>", block)
            ini = _re.search(r"<Initiated>([^<]+)</Initiated>", block)
            if k and u:
                items.append({"key": k.group(1), "upload_id": u.group(1),
                              "initiated_at": _parse_s3_time(ini.group(1)) if ini else None})
        truncated = "<IsTruncated>true</IsTruncated>" in r.text
        nk = _re.search(r"<NextKeyMarker>([^<]+)</NextKeyMarker>", r.text)
        nu = _re.search(r"<NextUploadIdMarker>([^<]+)</NextUploadIdMarker>", r.text)
        nxt = (nk.group(1), nu.group(1)) if truncated and nk and nu else None
        return items, nxt

    def abort_multipart(self, key, upload_id):
        r = self._request("DELETE", key, b"", {"uploadId": upload_id})
        if r.status_code in (200, 204): return "aborted"
        if r.status_code == 404 or b"NoSuchUpload" in r.content: return "already_gone"
        self._classify(r, "abort-multipart")

def _parse_s3_time(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None
