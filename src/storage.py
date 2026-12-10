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

def _sigv4_headers(method: str, host: str, canonical_uri: str, body: bytes,
                   access_key: str, secret_key: str, region: str = "us-east-1") -> dict:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()
    headers = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
    signed = ";".join(sorted(headers))
    canonical = "\n".join([method, canonical_uri, "", "".join(f"{k}:{headers[k]}\n" for k in sorted(headers)), signed, payload_hash])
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

    def _request(self, method: str, key: str, body: bytes = b"") -> httpx.Response:
        from urllib.parse import urlparse, quote
        host = urlparse(self.endpoint).netloc
        uri = f"/{self.bucket}/{quote(key, safe='/')}"
        headers = _sigv4_headers(method, host, uri, body, self._ak, self._sk)
        with httpx.Client(transport=self._transport, timeout=self._timeout, follow_redirects=False) as c:
            return c.request(method, f"{self.endpoint}{uri}", content=body, headers=headers)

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
            raise StorageError(f"minio DELETE failed: HTTP {r.status_code}")
