"""Chiamate ai modelli Claude (Anthropic) con output JSON strutturato e costo misurato.

Regole:
- ogni risposta è JSON validato da uno schema (output_config.format), mai testo libero;
- un rifiuto del modello o un output troncato sono errori espliciti, mai risultati vuoti;
- il costo di ogni chiamata è calcolato dai token effettivi (response.usage);
- nei log di sistema non finisce mai il contenuto del documento.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field

import anthropic

from .config import get_settings

# Prezzi in dollari per milione di token (input, output). Letture da cache: 10% dell'input,
# scritture in cache: 125% dell'input.
PREZZI = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-5": (2.00, 10.00),
}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """`fatale`: inutile continuare con le altre pagine (chiave, permessi, rete, richiesta errata)."""

    def __init__(self, msg: str, fatale: bool = False):
        super().__init__(msg)
        self.fatale = fatale


@dataclass
class Consumo:
    """Token e costo accumulati da più chiamate (thread-safe)."""
    chiamate: int = 0
    input: int = 0
    output: int = 0
    cache_lettura: int = 0
    cache_scrittura: int = 0
    costo_usd: float = 0.0
    modelli: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def aggiungi(self, modello: str, usage) -> float:
        inp, out = PREZZI.get(modello, PREZZI["claude-opus-5-5"])
        i = usage.input_tokens or 0
        o = usage.output_tokens or 0
        cr = usage.cache_read_input_tokens or 0
        cw = usage.cache_creation_input_tokens or 0
        costo = (i * inp + o * out + cr * inp * 0.1 + cw * inp * 1.25) / 1e6
        with self._lock:
            self.chiamate += 1
            self.input += i
            self.output += o
            self.cache_lettura += cr
            self.cache_scrittura += cw
            self.costo_usd += costo
            self.modelli[modello] = self.modelli.get(modello, 0) + 1
        return costo

    def as_dict(self) -> dict:
        return {"chiamate": self.chiamate, "token_input": self.input, "token_output": self.output,
                "token_cache_lettura": self.cache_lettura, "token_cache_scrittura": self.cache_scrittura,
                "costo_usd": round(self.costo_usd, 4), "modelli": dict(self.modelli)}


_client: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        # Le credenziali si leggono dall'ambiente (ANTHROPIC_API_KEY oppure `ant auth login`).
        _client = anthropic.Anthropic(max_retries=4, timeout=600)
    return _client


def chiama_json(*, modello: str, sistema: str, contenuto: list[dict], schema: dict,
                consumo: Consumo, effort: str = "medium", max_tokens: int = 32000) -> dict:
    """Una chiamata con risposta JSON conforme a `schema`. Il prompt di sistema è in cache."""
    kwargs = dict(
        model=modello,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": contenuto}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    if get_settings().ai_fallback:
        # In caso di rifiuto per falso positivo dei filtri di sicurezza, l'API ripete
        # la richiesta su un modello alternativo. Il modello che ha risposto è registrato.
        kwargs.update(betas=[FALLBACK_BETA], fallbacks="default")
    try:
        with client().beta.messages.stream(**kwargs) as stream:
            resp = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise LLMError("Chiave API Anthropic non valida o mancante (ANTHROPIC_API_KEY)", True) from e
    except anthropic.PermissionDeniedError as e:
        raise LLMError("La chiave API non ha i permessi per questo modello", True) from e
    except anthropic.RateLimitError as e:
        raise LLMError("Limite di richieste raggiunto anche dopo i tentativi: riprova più tardi", True) from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Errore dell'API Anthropic ({e.status_code})", e.status_code < 500) from e
    except anthropic.APIConnectionError as e:
        raise LLMError("Impossibile raggiungere l'API Anthropic (rete)", True) from e

    consumo.aggiungi(resp.model, resp.usage)
    if resp.stop_reason == "refusal":
        raise LLMError("Il modello ha rifiutato la richiesta")
    if resp.stop_reason == "max_tokens":
        raise LLMError("Risposta troncata: limite di token raggiunto")
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if text is None:
        raise LLMError("Risposta senza contenuto")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise LLMError("Risposta non in formato JSON") from e
