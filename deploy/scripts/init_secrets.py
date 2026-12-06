"""Create the secrets of a container deployment in ``deploy/secrets/`` (git-ignored).

Never prints a secret. Refuses to overwrite an existing secret (rotation is a deliberate,
documented procedure: RLS-OPS-001 §2, DEPLOYMENT.md §6). Also creates a self-signed TLS
certificate for ``localhost`` for local testing; replace it with an organisational certificate
for any shared deployment.

Usage (from the repository root):  uv run python deploy/scripts/init_secrets.py
"""

from __future__ import annotations

import base64
import datetime as dt
import ipaddress
import os
import secrets
import sys
from collections.abc import Callable
from pathlib import Path

SECRETS = Path(__file__).resolve().parents[1] / "secrets"


def token(nbytes: int = 48) -> str:
    return secrets.token_urlsafe(nbytes)


def aes_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


VALUES: dict[str, Callable[[], str]] = {
    "session_secret": lambda: token(48),
    "data_key": aes_key,
    "backup_key": aes_key,
    "inference_token": lambda: token(48),
    "metrics_token": lambda: token(48),
    "db_superuser_password": lambda: token(32),
    "db_owner_password": lambda: token(32),
    "db_app_password": lambda: token(32),
    "grafana_admin_password": lambda: token(24),
}


def write_new(path: Path, data: bytes) -> bool:
    if path.exists():
        return False
    # Compose (non-swarm) secrets are bind mounts that keep the host file mode, and the
    # services run as other uids (rls 10001, postgres 999, nginx 101). So the files are 0644 and
    # protection comes from the 0700 secrets folder, which no other host user can enter.
    # (Docker Desktop on Windows/macOS ignores these modes.)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return True


def tls_pair() -> tuple[bytes, bytes]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )


def postgres_tls() -> tuple[bytes, bytes, bytes]:
    """A deployment CA and a server certificate for the ``postgres`` service (verify-full)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "RLS deployment database CA")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "postgres")]))
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("postgres")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    # the CA key is not kept: a new server certificate means a new CA (re-run after deleting
    # the three pg_* files); no long-lived signing key sits on the host
    return (
        ca.public_bytes(serialization.Encoding.PEM),
        cert.public_bytes(serialization.Encoding.PEM),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )


def main() -> int:
    SECRETS.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        SECRETS.chmod(0o700)  # the folder, not the files, keeps other host users out
    created: list[str] = []
    kept: list[str] = []
    for name, make in VALUES.items():
        (created if write_new(SECRETS / f"{name}.txt", make().encode()) else kept).append(name)
    if not (SECRETS / "tls_cert.pem").exists():
        cert, key = tls_pair()
        write_new(SECRETS / "tls_cert.pem", cert)
        write_new(SECRETS / "tls_key.pem", key)
        created.append("tls (self-signed, localhost)")
    else:
        kept.append("tls")
    if not (SECRETS / "pg_ca.pem").exists():
        ca, cert, key = postgres_tls()
        write_new(SECRETS / "pg_ca.pem", ca)
        write_new(SECRETS / "pg_server_cert.pem", cert)
        write_new(SECRETS / "pg_server_key.pem", key)
        created.append("postgres tls (deployment CA + server certificate)")
    else:
        kept.append("postgres tls")
    print(f"secrets folder: {SECRETS}")
    print("created: " + (", ".join(created) or "none"))
    print("kept (already existed): " + (", ".join(kept) or "none"))
    print("ESCROW data_key, backup_key and session_secret (RLS-OPS-001 §2).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
