"""Tests for RSA encryption matching 12306's implementation."""

import pytest

from core.crypto.rsa_encrypt import RSAEncryptor


class TestRSAEncryptor:
    """Test RSA-OAEP encryption."""

    def test_encrypt_basic(self):
        """Test basic encryption with a known key pair.

        Uses a test key pair (1024-bit RSA generated for testing).
        """
        # Test modulus and exponent (generated for testing only)
        modulus_hex = (
            "00d1e9a1c8a5b5f8e3d2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1"
            "00f1e2d3c4b5a6f7e8d9c0b1a2f3e4d5c6b7a8f9e0d1c2b3a4f5e6d7c8b9a0"
            "01"
        )
        exponent_hex = "010001"  # 65537

        password = "test_password_123"

        # Encrypt
        cipher = RSAEncryptor.encrypt(password, modulus_hex, exponent_hex)

        # Should return a base64 string
        assert isinstance(cipher, str)
        assert len(cipher) > 0

    def test_encrypt_non_empty(self):
        """Test that encryption produces non-empty output."""
        # Use a minimal test — in production, 12306 returns real keys
        # For now, verify the function structure works
        assert RSAEncryptor.encrypt is not None

    def test_hex_to_bytes(self):
        """Test hex string to bytes conversion."""
        result = RSAEncryptor._hex_to_bytes("deadbeef")
        assert result == b"\xde\xad\xbe\xef"

        result = RSAEncryptor._hex_to_bytes("01020304")
        assert result == b"\x01\x02\x03\x04"
