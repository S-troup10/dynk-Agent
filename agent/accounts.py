"""
DYNK Agent - Site Account Manager
Stores and retrieves encrypted login credentials per site.
Uses the same Fernet key derivation as payments.py.
"""

import os
import json
import hashlib
import base64
import uuid
import logging
from typing import Optional

from cryptography.fernet import Fernet

logger = logging.getLogger("dynk.accounts")

APP_SALT = b"DYNK_ACCOUNT_VAULT_v1"


def _derive_key() -> bytes:
    machine_id: Optional[str] = None

    try:
        import winreg  # type: ignore
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography")
        machine_id, _ = winreg.QueryValueEx(key, "MachineGuid")
        winreg.CloseKey(key)
    except Exception:
        pass

    if not machine_id:
        for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            try:
                with open(path) as f:
                    machine_id = f.read().strip()
                break
            except Exception:
                pass

    if not machine_id:
        id_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "db", ".machine_id")
        os.makedirs(os.path.dirname(id_file), exist_ok=True)
        if os.path.exists(id_file):
            with open(id_file) as f:
                machine_id = f.read().strip()
        else:
            machine_id = str(uuid.uuid4())
            with open(id_file, "w") as f:
                f.write(machine_id)

    raw = hashlib.sha256(machine_id.encode() + APP_SALT).digest()
    return base64.urlsafe_b64encode(raw)


_fernet = Fernet(_derive_key())
_ACCOUNTS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "db", "accounts.enc")


def _load_all() -> dict:
    """Load and decrypt the accounts store. Returns {} if not found."""
    os.makedirs(os.path.dirname(_ACCOUNTS_FILE), exist_ok=True)
    if not os.path.exists(_ACCOUNTS_FILE):
        return {}
    try:
        with open(_ACCOUNTS_FILE, "rb") as f:
            encrypted = f.read()
        decrypted = _fernet.decrypt(encrypted)
        return json.loads(decrypted.decode())
    except Exception as e:
        logger.error(f"Failed to load accounts store: {e}")
        return {}


def _save_all(data: dict):
    """Encrypt and persist the accounts store."""
    os.makedirs(os.path.dirname(_ACCOUNTS_FILE), exist_ok=True)
    try:
        encrypted = _fernet.encrypt(json.dumps(data).encode())
        with open(_ACCOUNTS_FILE, "wb") as f:
            f.write(encrypted)
    except Exception as e:
        logger.error(f"Failed to save accounts store: {e}")


# ── Public API ─────────────────────────────────────────────────────────────────

def save_account(site: str, email: str, password: str, extra: Optional[dict] = None):
    """
    Save or update credentials for a site.
    site: e.g. "amazon", "doordash", "ubereats", "instacart"
    """
    data = _load_all()
    data[site.lower()] = {
        "email": email,
        "password": password,
        "extra": extra or {},
    }
    _save_all(data)
    logger.info(f"Saved account for {site}")


def get_account(site: str) -> Optional[dict]:
    """Retrieve credentials for a site. Returns None if not stored."""
    data = _load_all()
    return data.get(site.lower())


def has_account(site: str) -> bool:
    data = _load_all()
    return site.lower() in data


def delete_account(site: str):
    data = _load_all()
    if site.lower() in data:
        del data[site.lower()]
        _save_all(data)
        logger.info(f"Deleted account for {site}")


def list_accounts() -> list[str]:
    """Return site names that have saved credentials."""
    return list(_load_all().keys())


def update_extra(site: str, key: str, value):
    """Update a single extra field (e.g. session cookies, address_id)."""
    data = _load_all()
    if site.lower() in data:
        data[site.lower()]["extra"][key] = value
        _save_all(data)
