"""Certificado local autoassinado para a conversa PC <-> celular.

Ideia aproveitada do SaveBridge 0.9.0 enviado pelo usuário: em vez de
HTTP puro na rede local, o PC gera um certificado próprio uma vez e o
app do celular/Odin fixa a impressão digital (SHA-256) dele. Assim a
conversa vai criptografada e o celular sabe que está falando com este
PC, não com outro aparelho na rede.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import ssl
from pathlib import Path


def ensure_certificate(folder: Path) -> tuple[Path, Path, str]:
    """Garante server.crt/server.key em `folder` e devolve
    (certificado, chave, impressão digital SHA-256 em hex)."""
    folder.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = folder / "server.crt", folder / "server.key"
    if not (cert_path.exists() and key_path.exists()):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, "SaveBridge local")])
        start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(start)
            .not_valid_after(start + dt.timedelta(days=3650))
            .sign(key, hashes.SHA256()))
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()))
        cert_path.write_bytes(
            cert.public_bytes(serialization.Encoding.PEM))
    der = ssl.PEM_cert_to_DER_cert(cert_path.read_text())
    return cert_path, key_path, hashlib.sha256(der).hexdigest()


def short_fingerprint(fingerprint: str) -> str:
    """Forma curta para conferir a olho nos dois aparelhos."""
    return " ".join(fingerprint[i:i + 4] for i in range(0, 16, 4)).upper()


def server_context(folder: Path) -> tuple[ssl.SSLContext, str]:
    cert_path, key_path, fingerprint = ensure_certificate(folder)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert_path), str(key_path))
    return context, fingerprint
