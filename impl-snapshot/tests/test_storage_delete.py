"""M2-1D-I-FIX1: storage delete() regression tests.

Covers the delete() methods added to LocalStorage and MinioStorage in
M2-1D-I, plus ArtifactService.delete() end to end. Fake credentials and
MockTransport only; no real Silo/MinIO/Manus calls.
"""
import httpx
import pytest
from app.artifacts import ArtifactService, ArtifactError
from app.storage import LocalStorage, MinioStorage, StorageError


# ---- LocalStorage ----

def test_local_delete_existing_file(tmp_path):
    st = LocalStorage(str(tmp_path / "s"))
    st.put("a/b.txt", b"data")
    assert st.exists("a/b.txt") is True
    st.delete("a/b.txt")
    assert st.exists("a/b.txt") is False


def test_local_delete_missing_file_is_idempotent(tmp_path):
    st = LocalStorage(str(tmp_path / "s"))
    st.delete("never-existed.txt")  # must not raise
    st.delete("never-existed.txt")


def test_local_delete_rejects_path_escape(tmp_path):
    st = LocalStorage(str(tmp_path / "s"))
    with pytest.raises(StorageError):
        st.delete("../escape.txt")
    with pytest.raises(StorageError):
        st.delete("a/../../escape.txt")


# ---- MinioStorage (MockTransport) ----

def _minio_with_delete_status(status, store=None):
    store = {} if store is None else store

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
        if request.method == "DELETE":
            if status in (200, 204):
                store.pop(key, None)
            return httpx.Response(status)
        return httpx.Response(405)

    m = MinioStorage("http://minio:9000", "amos-artifacts", "fake-ak", "fake-sk",
                     transport=httpx.MockTransport(handler))
    return m, store


@pytest.mark.parametrize("status", [200, 204])
def test_minio_delete_success_statuses(status):
    m, store = _minio_with_delete_status(status)
    m.put("obj.bin", b"x")
    assert "obj.bin" in store
    m.delete("obj.bin")
    assert m.exists("obj.bin") is False


def test_minio_delete_404_is_idempotent():
    m, _store = _minio_with_delete_status(404)
    m.delete("ghost.bin")  # 404 on delete = already gone, not an error


@pytest.mark.parametrize("status", [400, 403, 500, 503])
def test_minio_delete_error_status_raises(status):
    m, _store = _minio_with_delete_status(status)
    with pytest.raises(StorageError):
        m.delete("obj.bin")


# ---- ArtifactService.delete end to end ----

def test_artifact_service_delete_local_backend(db, tmp_path):
    svc = ArtifactService(db, storage=LocalStorage(str(tmp_path / "store")))
    a = svc.register_bytes(b"to be deleted", "del.txt")
    key = a.storage_key
    assert svc.storage.exists(key) is True
    svc.delete(a.artifact_id)
    assert svc.storage.exists(key) is False
    with pytest.raises(ArtifactError):
        svc.get(a.artifact_id)


def test_artifact_service_delete_minio_backend(db):
    m, store = _minio_with_delete_status(204)
    svc = ArtifactService(db, storage=m)
    a = svc.register_bytes(b"to be deleted", "del.txt")
    assert a.storage_key in store
    svc.delete(a.artifact_id)
    assert a.storage_key not in store
    with pytest.raises(ArtifactError):
        svc.get(a.artifact_id)


def test_artifact_service_delete_discovered_metadata_only(db, tmp_path):
    # Discovered artifacts have no stored bytes; delete must still remove
    # the DB record without touching storage.
    svc = ArtifactService(db, storage=LocalStorage(str(tmp_path / "store")))
    a = svc.register_discovered("meta.pdf", "application/pdf", source="adapter")
    svc.delete(a.artifact_id)
    with pytest.raises(ArtifactError):
        svc.get(a.artifact_id)
