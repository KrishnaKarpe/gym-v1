from datetime import datetime, date
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation
import uuid


def now(app):
    return datetime.now(ZoneInfo(app.config["APP_TIMEZONE"]))


def today(app):
    return now(app).date()


def timestamp(app):
    return now(app).isoformat(timespec="seconds")


def new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def parse_date(value):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def parse_money(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    if amount.as_tuple().exponent < -2:
        return None
    return amount.quantize(Decimal("0.01"))


def money_text(amount):
    return f"{Decimal(str(amount or '0')).quantize(Decimal('0.01')):.2f}"


def bool_text(value):
    return "true" if str(value).lower() in {"1", "true", "yes"} else "false"


def normalize_name(value):
    return " ".join((value or "").split()).casefold()


def csv_safe(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text
