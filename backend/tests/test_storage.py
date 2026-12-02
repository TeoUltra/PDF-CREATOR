import pytest
from cryptography.exceptions import InvalidTag

from aerodoc.crypto import generate_master_key
from aerodoc.storage import BlobStore


def test_cifrato_su_disco_e_leggibile(tmp_path):
    store = BlobStore(tmp_path, generate_master_key())
    data = b"%PDF-1.7 contenuto riservato del manuale"
    d = store.put(data)
    on_disk = next(tmp_path.rglob(d)).read_bytes()
    assert b"riservato" not in on_disk
    assert store.get(d) == data


def test_chiave_sbagliata_fallisce(tmp_path):
    d = BlobStore(tmp_path, generate_master_key()).put(b"dati")
    with pytest.raises(InvalidTag):
        BlobStore(tmp_path, generate_master_key()).get(d)


def test_cancellazione_definitiva(tmp_path):
    store = BlobStore(tmp_path, generate_master_key())
    d = store.put(b"dati")
    assert store.delete(d) and not store.exists(d)
