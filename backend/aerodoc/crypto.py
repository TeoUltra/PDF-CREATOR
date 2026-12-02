"""Cifratura a riposo: AES-256-GCM a livello applicativo.

Ogni blob viene cifrato con una chiave dati casuale (DEK) a sua volta cifrata
con la chiave master (envelope encryption). Così lo storage sottostante
(disco locale o S3) non vede mai il contenuto in chiaro.
"""
import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"ADX1"
_NONCE = 12


def _load_key(master_key_b64: str) -> bytes:
    key = base64.b64decode(master_key_b64)
    if len(key) != 32:
        raise ValueError("La chiave master deve essere di 32 byte (AES-256)")
    return key


def encrypt(plaintext: bytes, master_key_b64: str, aad: bytes = b"") -> bytes:
    master = AESGCM(_load_key(master_key_b64))
    dek = AESGCM.generate_key(bit_length=256)
    n1, n2 = os.urandom(_NONCE), os.urandom(_NONCE)
    wrapped = master.encrypt(n1, dek, MAGIC)
    body = AESGCM(dek).encrypt(n2, plaintext, aad)
    return MAGIC + n1 + len(wrapped).to_bytes(2, "big") + wrapped + n2 + body


def decrypt(blob: bytes, master_key_b64: str, aad: bytes = b"") -> bytes:
    if blob[:4] != MAGIC:
        raise ValueError("Formato del blob non riconosciuto")
    p = 4
    n1 = blob[p:p + _NONCE]; p += _NONCE
    wlen = int.from_bytes(blob[p:p + 2], "big"); p += 2
    wrapped = blob[p:p + wlen]; p += wlen
    n2 = blob[p:p + _NONCE]; p += _NONCE
    dek = AESGCM(_load_key(master_key_b64)).decrypt(n1, wrapped, MAGIC)
    return AESGCM(dek).decrypt(n2, blob[p:], aad)


def generate_master_key() -> str:
    return base64.b64encode(AESGCM.generate_key(bit_length=256)).decode()


if __name__ == "__main__":
    print(generate_master_key())
