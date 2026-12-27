"""Secure credential storage using Windows Credential Manager (keyring)."""
from __future__ import annotations

import os
import secrets
import keyring

SERVICE_NAME = "ANKA_Assistant"


class CredentialStore:
    """Manages API keys and tokens without hardcoding or plaintext persistence."""

    @staticmethod
    def get_secret(key_name: str, env_fallback: str | None = None) -> str | None:
        try:
            value = keyring.get_password(SERVICE_NAME, key_name)
            if value:
                return value.strip()
        except Exception:
            pass
        if env_fallback:
            env_val = os.getenv(env_fallback)
            if env_val:
                return env_val.strip()
        return None

    @staticmethod
    def set_secret(key_name: str, secret_value: str) -> bool:
        try:
            cleaned = secret_value.strip()
            if not cleaned:
                CredentialStore.delete_secret(key_name)
                return True
            keyring.set_password(SERVICE_NAME, key_name, cleaned)
            return True
        except Exception:
            return False

    @staticmethod
    def delete_secret(key_name: str) -> bool:
        try:
            keyring.delete_password(SERVICE_NAME, key_name)
            return True
        except Exception:
            return False

    @classmethod
    def get_nvidia_api_key(cls) -> str | None:
        return cls.get_secret("nvidia_api_key", env_fallback="NVIDIA_API_KEY")

    @classmethod
    def set_nvidia_api_key(cls, api_key: str) -> bool:
        return cls.set_secret("nvidia_api_key", api_key)

    @classmethod
    def get_groq_api_key(cls) -> str | None:
        return cls.get_secret("groq_api_key", env_fallback="GROQ_API_KEY")

    @classmethod
    def set_groq_api_key(cls, api_key: str) -> bool:
        return cls.set_secret("groq_api_key", api_key)

    @classmethod
    def get_or_create_mobile_token(cls) -> str:
        tok = cls.get_secret("mobile_pairing_token")
        if tok:
            return tok
        new_tok = secrets.token_urlsafe(24)
        cls.set_secret("mobile_pairing_token", new_tok)
        return new_tok

    @classmethod
    def regenerate_mobile_token(cls) -> str:
        new_tok = secrets.token_urlsafe(24)
        cls.set_secret("mobile_pairing_token", new_tok)
        return new_tok
