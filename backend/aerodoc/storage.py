"""Archivio blob cifrato, indirizzato per contenuto (SHA-256 del testo in chiaro)."""
import hashlib
from pathlib import Path

from . import crypto


class BlobStore:
    def __init__(self, root: Path, master_key_b64: str):
        self.root = Path(root)
        self.key = master_key_b64

    def _path(self, digest: str) -> Path:
        return self.root / digest[:2] / digest

    def put(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        path = self._path(digest)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(crypto.encrypt(data, self.key, aad=digest.encode()))
            tmp.replace(path)
        return digest

    def get(self, digest: str) -> bytes:
        data = crypto.decrypt(self._path(digest).read_bytes(), self.key, aad=digest.encode())
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Integrità del blob compromessa")
        return data

    def exists(self, digest: str) -> bool:
        return self._path(digest).exists()

    def delete(self, digest: str) -> bool:
        """Cancellazione definitiva (sovrascrittura + rimozione)."""
        path = self._path(digest)
        if not path.exists():
            return False
        path.write_bytes(b"\0" * path.stat().st_size)
        path.unlink()
        return True
