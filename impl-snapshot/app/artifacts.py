"""Artifact service — registration, hashing, storage, verification.

Rules (enforced here, not by callers):
- An artifact becomes `verified` only when AMOS itself hashed the actual
  bytes (at ingestion, or later by re-reading storage and comparing).
- Metadata-only discoveries (e.g. from an adapter's artifact listing) are
  registered as `discovered_unverified` with sha256=None and can never be
  promoted without bytes.
- Signed URLs and query strings are never accepted as artifact input.
"""
import hashlib
from sqlalchemy.orm import Session
from .models import Artifact, new_id
from .storage import LocalStorage, MinioStorage

class ArtifactError(Exception):
    pass

def _safe_key(artifact_id: str, filename: str) -> str:
    name = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in filename)[-120:] or "file"
    return f"{artifact_id}/{name}"

class ArtifactService:
    def __init__(self, db: Session, storage=None):
        self.db = db
        # Backend selection (issue 6): MinIO when MINIO_ENDPOINT is
        # configured (the Compose stack sets it), local disk otherwise.
        # Every operation — register, read, verify, delete — goes through
        # the SAME selected backend.
        self.storage = storage if storage is not None else _default_storage()

    def register_bytes(self, data: bytes, filename: str, media_type: str | None = None,
                       task_id: str | None = None, agent_id: str | None = None,
                       source: str = "upload") -> Artifact:
        artifact_id = new_id()
        key = _safe_key(artifact_id, filename)
        self.storage.put(key, data)
        art = Artifact(artifact_id=artifact_id, task_id=task_id, agent_id=agent_id,
                       filename=filename, media_type=media_type,
                       sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data),
                       storage_backend=self.storage.name, storage_key=key,
                       verification_status="verified", source=source)
        self.db.add(art)
        self.db.commit()
        return art

    def register_discovered(self, filename: str, media_type: str | None = None,
                            task_id: str | None = None, agent_id: str | None = None,
                            source: str = "adapter") -> Artifact:
        """Metadata only: no bytes seen, no hash claimed, never verified."""
        art = Artifact(artifact_id=new_id(), task_id=task_id, agent_id=agent_id,
                       filename=filename, media_type=media_type, sha256=None, size_bytes=None,
                       storage_backend=None, storage_key=None,
                       verification_status="discovered_unverified", source=source)
        self.db.add(art)
        self.db.commit()
        return art

    def get(self, artifact_id: str) -> Artifact:
        art = self.db.get(Artifact, artifact_id)
        if art is None:
            raise ArtifactError(f"artifact not found: {artifact_id}")
        return art

    def read_bytes(self, artifact_id: str) -> bytes:
        art = self.get(artifact_id)
        if not art.storage_key:
            raise ArtifactError("artifact has no stored bytes (discovered metadata only)")
        return self.storage.get(art.storage_key)

    def verify(self, artifact_id: str) -> Artifact:
        """Re-read stored bytes and compare against the recorded hash."""
        art = self.get(artifact_id)
        if not art.storage_key or not art.sha256:
            raise ArtifactError("artifact has no stored bytes/hash to verify")
        data = self.storage.get(art.storage_key)
        actual = hashlib.sha256(data).hexdigest()
        if actual != art.sha256 or len(data) != art.size_bytes:
            art.verification_status = "discovered_unverified"  # bytes do not match the record
            self.db.commit()
            raise ArtifactError("artifact integrity check failed: stored bytes do not match recorded sha256/size")
        art.verification_status = "verified"
        self.db.commit()
        return art

    def delete(self, artifact_id: str) -> None:
        art = self.get(artifact_id)
        if art.storage_key:
            self.storage.delete(art.storage_key)
        self.db.delete(art)
        self.db.commit()

    def list_for_task(self, task_id: str) -> list[Artifact]:
        return self.db.query(Artifact).filter_by(task_id=task_id).order_by(Artifact.created_at).all()

def _default_storage():
    import os
    if os.environ.get("MINIO_ENDPOINT"):
        return MinioStorage.from_env()
    return LocalStorage(_default_root())

def _default_root() -> str:
    import os
    return os.environ.get("AMOS_ARTIFACT_DIR", "./data/artifacts")
