from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AERODOC_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://aerodoc:aerodoc@localhost:5432/aerodoc"
    # Chiave master AES-256 in base64 (32 byte). Generare con: python -m aerodoc.crypto
    master_key: str
    storage_dir: Path = Path("data/blobs")
    # Modalità attive. La A (documento con diritti) è l'MVP; la B arriva dopo.
    enabled_modes: list[str] = ["A", "B"]
    # Nota minima richiesta per accettare manualmente uno step non verde.
    min_override_note_chars: int = 20
    # Processi paralleli per l'OCR (0 = automatico, fino a 8).
    ocr_workers: int = 0
    # Nome mostrato nell'interfaccia se l'utente non ne indica uno.
    local_user: str = "utente-locale"

    # --- AI (Step 3 e 4). La chiave si legge da ANTHROPIC_API_KEY (o da `ant auth login`).
    ai_modello_trascrizione: str = "claude-opus-5-5"
    ai_modello_scrittura: str = "claude-opus-5-5"
    ai_effort: str = "medium"
    # Pagine elaborate in parallelo.
    ai_parallelo: int = 4
    # Ripiego automatico su un altro modello se il primo rifiuta per un falso positivo.
    ai_fallback: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
