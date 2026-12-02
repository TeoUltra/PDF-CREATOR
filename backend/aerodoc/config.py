from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AERODOC_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://aerodoc:aerodoc@localhost:5432/aerodoc"
    # Chiave master AES-256 in base64 (32 byte). Generare con: python -m aerodoc.crypto
    master_key: str
    storage_dir: Path = Path("data/blobs")
    # MVP: solo Modalità B. La Modalità A si abilita in Fase 2.
    enabled_modes: list[str] = ["B"]
    # Nota minima richiesta per accettare manualmente uno step non verde.
    min_override_note_chars: int = 20
    # Processi paralleli per l'OCR (0 = automatico, fino a 8).
    ocr_workers: int = 0
    # Nome mostrato nell'interfaccia se l'utente non ne indica uno.
    local_user: str = "utente-locale"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
