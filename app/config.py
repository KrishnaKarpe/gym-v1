import base64
import binascii
import os
from dotenv import load_dotenv
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _int_setting(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        raise RuntimeError(f"{name} must be an integer")


def _decode_b64(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required setting: {name}")
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        raise RuntimeError(f"{name} must contain a valid Base64-encoded UTF-8 value")
    if not decoded:
        raise RuntimeError(f"{name} decoded to an empty value")
    return decoded


def load_config(root_path):
    load_dotenv(os.path.join(root_path, "..", ".env"))
    secret = os.getenv("SESSION_SECRET")
    if not secret:
        raise RuntimeError("Missing required setting: SESSION_SECRET")
    timezone = os.getenv("APP_TIMEZONE", "UTC")
    try:
        ZoneInfo(timezone)
    except ZoneInfoNotFoundError:
        raise RuntimeError("APP_TIMEZONE must be a valid IANA timezone")

    data_dir = os.getenv("DATA_DIR", "data")
    backup_dir = os.getenv("BACKUP_DIR", "backups")
    if not os.path.isabs(data_dir):
        data_dir = os.path.abspath(os.path.join(root_path, "..", data_dir))
    if not os.path.isabs(backup_dir):
        backup_dir = os.path.abspath(os.path.join(root_path, "..", backup_dir))

    debug = os.getenv("DEBUG", "false").lower() in {"1", "true", "yes", "on"}
    return {
        "ADMIN_USERNAME": _decode_b64("ADMIN_USERNAME_B64"),
        "ADMIN_PASSWORD": _decode_b64("ADMIN_PASSWORD_B64"),
        "SESSION_SECRET": secret,
        "DATA_DIR": data_dir,
        "BACKUP_DIR": backup_dir,
        "EXPIRY_WARNING_DAYS": _int_setting("EXPIRY_WARNING_DAYS", 5),
        "SESSION_INACTIVITY_MINUTES": _int_setting("SESSION_INACTIVITY_MINUTES", 30),
        "APP_TIMEZONE": timezone,
        "CURRENCY_LABEL": os.getenv("CURRENCY_LABEL", "USD"),
        "HOST": os.getenv("HOST", "127.0.0.1"),
        "PORT": _int_setting("PORT", 5000),
        "DEBUG": debug,
    }
