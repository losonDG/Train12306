"""RSA-OAEP encryption matching 12306's frontend JavaScript implementation.

12306 uses PKCS#1 v2.1 OAEP with MGF1(SHA-1).
Using the wrong padding scheme results in 'password error'.
"""

import base64
from typing import Tuple

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.backends import default_backend


class RSAEncryptor:
    """Encrypt password using 12306's exact RSA-OAEP parameters."""

    @staticmethod
    def _hex_to_bytes(hex_str: str) -> bytes:
        """Convert hex string to big-endian bytes."""
        return bytes.fromhex(hex_str)

    @staticmethod
    def _build_public_key(modulus_hex: str, exponent_hex: str) -> rsa.RSAPublicKey:
        """Build an RSA public key from modulus and exponent hex strings.

        12306 returns modulus/exponent as hex from /otn/HttpSecurity/GetPublicKey.
        """
        modulus_bytes = RSAEncryptor._hex_to_bytes(modulus_hex)
        exponent_bytes = RSAEncryptor._hex_to_bytes(exponent_hex)

        modulus_int = int.from_bytes(modulus_bytes, "big")
        exponent_int = int.from_bytes(exponent_bytes, "big")

        public_numbers = rsa.RSAPublicNumbers(exponent_int, modulus_int)
        return public_numbers.public_key(default_backend())

    @staticmethod
    def encrypt(password: str, modulus_hex: str, exponent_hex: str) -> str:
        """Encrypt password using RSA-OAEP with MGF1(SHA-1).

        Args:
            password: Plain text password.
            modulus_hex: RSA modulus as hex string from 12306.
            exponent_hex: RSA public exponent as hex string from 12306.

        Returns:
            Base64-encoded ciphertext string.
        """
        public_key = RSAEncryptor._build_public_key(modulus_hex, exponent_hex)

        ciphertext = public_key.encrypt(
            password.encode("utf-8"),
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA1()),
                algorithm=hashes.SHA1(),
                label=None,
            ),
        )

        return base64.b64encode(ciphertext).decode("ascii")

    @staticmethod
    def get_public_key_pem(modulus_hex: str, exponent_hex: str) -> str:
        """Get PEM representation of the public key (for debugging)."""
        public_key = RSAEncryptor._build_public_key(modulus_hex, exponent_hex)
        return public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
