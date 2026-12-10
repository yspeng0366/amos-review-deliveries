"""Artifact & storage tests: hashing, verification, tamper demotion,
discovered-vs-verified separation, local path safety, MinIO via fake transport."""
import hashlib
import httpx
import pytest
from app.artifacts import ArtifactService, ArtifactError
from app.storage import LocalStorage, MinioStorage, StorageError

@pytest.fixture()
def svc(db, tmp_path):
    return ArtifactService(db, storage=LocalStorage(str(tmp_path / "store")))

def test_register_bytes_is_verified_with_real_hash(svc):
    data = b"hello amos"
    a = svc.register_bytes(data, "note.txt", "text/plain", task_id="t1", agent_id="mock")
    assert a.verification_status == "verified"
    assert a.sha256 == hashlib.sha256(data).hexdigest()
    assert a.size_bytes == len(data)
    assert svc.read_bytes(a.artifact_id) == data
    assert svc.verify(a.artifact_id).verification_status == "verified"

def test_tampered_bytes_fail_verification_and_demote(svc, tmp_path):
    a = svc.register_bytes(b"original", "f.bin")
    key_path = tmp_path / "store" / a.storage_key
    key_path.write_bytes(b"tampered!")
    with pytest.raises(ArtifactError):
        svc.verify(a.artifact_id)
    assert svc.get(a.artifact_id).verification_status == "discovered_unverified"

def test_discovered_is_never_verified(svc):
    a = svc.register_discovered("report.pdf", "application/pdf", source="adapter")
    assert a.sha256 is None and a.size_bytes is None
    assert a.verification_status == "discovered_unverified"
    with pytest.raises(ArtifactError):
        svc.read_bytes(a.artifact_id)
    with pytest.raises(ArtifactError):
        svc.verify(a.artifact_id)

def test_local_storage_rejects_escape(tmp_path):
    st = LocalStorage(str(tmp_path / "s"))
    with pytest.raises(StorageError):
        st.put("../escape.txt", b"x")
    with pytest.raises(StorageError):
        st.get("../escape.txt")

def test_minio_roundtrip_with_fake_transport():
    store = {}
    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.split("/", 2)[-1]
        assert request.headers.get("Authorization", "").startswith("AWS4-HMAC-SHA256")
        if request.method == "PUT":
            store[key] = request.content
            return httpx.Response(200)
        if request.method == "GET":
            if key in store:
                return httpx.Response(200, content=store[key])
            return httpx.Response(404)
        if request.method == "HEAD":
            return httpx.Response(200 if key in store else 404)
        return httpx.Response(405)
    m = MinioStorage("http://minio:9000", "amos-artifacts", "ak", "sk",
                     transport=httpx.MockTransport(handler))
    m.put("a/b.txt", b"minio-bytes")
    assert m.exists("a/b.txt") is True
    assert m.get("a/b.txt") == b"minio-bytes"
    assert m.exists("nope") is False
    with pytest.raises(StorageError):
        m.get("nope")
