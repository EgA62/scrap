"""Generación de certificados CA y server para MITM HTTPS."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.x509.oid import NameOID


class CertificateManager:
    """Gestiona generación y caching de certificados TLS para el proxy."""

    # Nombres compatibles con mitmproxy
    CA_CERT_NAME = "mitmproxy-ca-cert.pem"
    CA_KEY_NAME = "mitmproxy-ca.pem"

    def __init__(self, cert_dir: Path, key_size: int = 2048) -> None:
        """
        Inicializa el gestor de certificados.

        Args:
            cert_dir: directorio donde almacenar CA y certs por hostname
            key_size: tamaño de clave RSA (default 2048)
        """
        self.cert_dir = Path(cert_dir)
        self.key_size = key_size
        self.ca_cert_path = self.cert_dir / self.CA_CERT_NAME
        self.ca_key_path = self.cert_dir / self.CA_KEY_NAME

    def _ca_bundle_has_cert(self) -> bool:
        """mitmproxy lee ``mitmproxy-ca.pem`` como clave + cert PEM en un solo archivo (ver mitmproxy.certs.CertStore.create_store)."""
        try:
            return len(x509.load_pem_x509_certificates(self.ca_key_path.read_bytes())) >= 1
        except Exception:
            return False

    def _repair_legacy_split_ca_pem(self) -> None:
        """Versiones anteriores guardaban solo la clave en ``mitmproxy-ca.pem``; mitmproxy necesita clave+cert concatenados."""
        raw_keyfile = self.ca_key_path.read_bytes()
        cert_pem = self.ca_cert_path.read_bytes()
        key = load_pem_private_key(raw_keyfile, password=None)
        key_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
        self.ca_key_path.write_bytes(key_pem + cert_pem)
        self.ca_key_path.chmod(0o600)

    def ensure_ca(self) -> tuple[Path, Path]:
        """
        Verifica que exista CA; si no, la genera.

        Returns:
            (cert_path, key_path) tupla de rutas a certificado y clave de CA
        """
        self.cert_dir.mkdir(parents=True, exist_ok=True)
        self.cert_dir.chmod(0o700)

        if self.ca_cert_path.exists() and self.ca_key_path.exists():
            if self._ca_bundle_has_cert():
                return self.ca_cert_path, self.ca_key_path
            self._repair_legacy_split_ca_pem()
            return self.ca_cert_path, self.ca_key_path

        # Generar CA
        ca_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=self.key_size,
        )

        subject = issuer = x509.Name(
            [
                x509.NameAttribute(NameOID.COMMON_NAME, "scrapeo CA"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "scrapeo"),
            ]
        )

        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=365 * 10))
            .add_extension(
                x509.BasicConstraints(ca=True, path_length=None),
                critical=True,
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    key_cert_sign=True,
                    crl_sign=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .sign(ca_key, hashes.SHA256())
        )

        cert_pem = ca_cert.public_bytes(serialization.Encoding.PEM)
        key_pem = ca_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )

        with open(self.ca_cert_path, "wb") as f:
            f.write(cert_pem)
        self.ca_cert_path.chmod(0o644)

        with open(self.ca_key_path, "wb") as f:
            f.write(key_pem + cert_pem)
        self.ca_key_path.chmod(0o600)

        return self.ca_cert_path, self.ca_key_path

    def get_or_create_cert(self, hostname: str) -> Path:
        """
        Obtiene o crea certificado para un hostname.

        Args:
            hostname: dominio para el cual generar cert (ej. "example.com")

        Returns:
            Path al certificado PEM para el hostname
        """
        # Validar que CA existe
        if not self.ca_cert_path.exists() or not self.ca_key_path.exists():
            self.ensure_ca()

        # Path del cert en caché
        cert_path = self.cert_dir / f"{hostname}.pem"
        if cert_path.exists():
            return cert_path

        # Cargar CA
        with open(self.ca_cert_path, "rb") as f:
            ca_cert_data = f.read()
        ca_cert = x509.load_pem_x509_certificate(ca_cert_data)

        with open(self.ca_key_path, "rb") as f:
            ca_key_data = f.read()
        ca_key = load_pem_private_key(ca_key_data, password=None)

        # Generar cert para hostname
        server_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=self.key_size,
        )

        subject = x509.Name(
            [
                x509.NameAttribute(NameOID.COMMON_NAME, hostname),
            ]
        )

        server_cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(ca_cert.issuer)
            .public_key(server_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=365))
            .add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.DNSName(hostname),
                        x509.DNSName(f"*.{hostname}"),
                    ]
                ),
                critical=False,
            )
            .sign(ca_key, hashes.SHA256())
        )

        # Combinar cert + clave en un PEM
        cert_pem = server_cert.public_bytes(serialization.Encoding.PEM)
        key_pem = server_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )

        with open(cert_path, "wb") as f:
            f.write(cert_pem)
            f.write(key_pem)
        cert_path.chmod(0o600)

        return cert_path
