"""
DYNK Agent - Payment Vault
Stores payment cards encrypted locally using Fernet symmetric encryption.
The encryption key is derived from a machine-specific identifier so data cannot
be trivially moved to another machine.
"""

import os
import uuid
import hashlib
import base64
import json
from typing import Optional

from cryptography.fernet import Fernet

from agent import memory


def _derive_key() -> bytes:
    """
    Derive a stable Fernet key from a machine-specific identifier.
    We combine the machine's UUID (from /etc/machine-id on Linux or the
    Windows MachineGuid registry value) with a fixed application salt.
    Falls back to a file-based UUID stored in the db dir.
    """
    app_salt = b"DYNK_PAYMENT_VAULT_v1"

    machine_id: Optional[str] = None

    # Windows
    try:
        import winreg  # type: ignore
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
        )
        machine_id, _ = winreg.QueryValueEx(key, "MachineGuid")
        winreg.CloseKey(key)
    except Exception:
        pass

    # Linux / macOS fallback
    if not machine_id:
        for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            try:
                with open(path) as f:
                    machine_id = f.read().strip()
                break
            except Exception:
                pass

    # Last resort: persistent file in db dir
    if not machine_id:
        id_file = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "db", ".machine_id"
        )
        os.makedirs(os.path.dirname(id_file), exist_ok=True)
        if os.path.exists(id_file):
            with open(id_file) as f:
                machine_id = f.read().strip()
        else:
            machine_id = str(uuid.uuid4())
            with open(id_file, "w") as f:
                f.write(machine_id)

    raw = hashlib.sha256(machine_id.encode() + app_salt).digest()
    return base64.urlsafe_b64encode(raw)


_fernet = Fernet(_derive_key())


def _encrypt(data: dict) -> str:
    return _fernet.encrypt(json.dumps(data).encode()).decode()


def _decrypt(token: str) -> dict:
    return json.loads(_fernet.decrypt(token.encode()).decode())


# ── Public API ────────────────────────────────────────────────────────────────

def add_card(label: str, number: str, expiry: str, cvv: str,
             card_type: str = "Visa", make_default: bool = False) -> dict:
    """
    Encrypt and persist a payment card.
    Returns a safe (masked) representation.
    """
    number_clean = number.replace(" ", "").replace("-", "")
    last4 = number_clean[-4:]

    payload = {
        "number": number_clean,
        "expiry": expiry,
        "cvv": cvv,
        "card_type": card_type,
    }
    encrypted = _encrypt(payload)

    existing_cards = memory.get_payment_methods()
    is_default = make_default or len(existing_cards) == 0  # First card is always default

    payment_id = memory.save_payment_method(
        label=label,
        card_type=card_type,
        last4=last4,
        encrypted_data=encrypted,
        is_default=is_default,
    )

    return {
        "id": payment_id,
        "label": label,
        "type": card_type,
        "last4": last4,
        "is_default": is_default,
    }


def get_cards() -> list[dict]:
    """Return all stored cards with masked numbers (no sensitive data)."""
    return memory.get_payment_methods()


def get_card_details(payment_id: int) -> Optional[dict]:
    """Decrypt and return full card details. Use with caution."""
    encrypted = memory.get_payment_method_encrypted(payment_id)
    if not encrypted:
        return None
    try:
        return _decrypt(encrypted)
    except Exception:
        return None


def remove_card(payment_id: int):
    memory.delete_payment_method(payment_id)


def set_default_card(payment_id: int):
    memory.set_default_payment(payment_id)


def process_dummy_payment(amount: float, payment_id: Optional[int] = None) -> dict:
    """
    Simulate a payment transaction.
    In Phase 1 this always succeeds and returns a mock transaction ID.
    """
    import random
    import string

    # Validate spending limits
    settings_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "config", "settings.json"
    )
    try:
        with open(settings_path) as f:
            settings = json.load(f)
        limit = settings.get("spending_limits", {}).get("per_transaction", 100)
        if amount > limit:
            return {
                "success": False,
                "error": f"Amount ${amount:.2f} exceeds per-transaction limit of ${limit:.2f}",
                "transaction_id": None,
            }
    except Exception:
        pass

    tx_id = "DYNK-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=10))
    return {
        "success": True,
        "transaction_id": tx_id,
        "amount": amount,
        "currency": "USD",
        "message": "Payment processed successfully (simulated)",
    }
