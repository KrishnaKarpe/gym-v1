from decimal import Decimal
from datetime import date, timedelta
import uuid
from .utils import today
from .utils import timestamp


def membership_for_member(app, member_id):
    storage = app.extensions["storage"]
    periods = [r for r in storage.read("memberships.csv")
               if r["member_id"] == member_id and r["is_void"].lower() != "true"]
    day = today(app)
    current = [p for p in periods if p["start_date"] <= day.isoformat() <= p["expiry_date"]]
    if current:
        start = min(p["start_date"] for p in current)
        end = max(p["expiry_date"] for p in current)
        renewal_end = end
        end_day = date.fromisoformat(end)
        for p in periods:
            ps = date.fromisoformat(p["start_date"])
            pe = date.fromisoformat(p["expiry_date"])
            if ps <= end_day + timedelta(days=1) and pe > end_day:
                renewal_end = pe.isoformat()
                end_day = pe
                break
        end_day = date.fromisoformat(renewal_end)
        remaining = (end_day - day).days
        warning = app.config["EXPIRY_WARNING_DAYS"]
        status = "Expiring soon" if remaining <= warning else "Current"
        return {"status": status, "start": start, "expiry": renewal_end, "days": remaining}
    future = [p for p in periods if p["start_date"] > day.isoformat()]
    if future:
        period = min(future, key=lambda p: p["start_date"])
        return {"status":"Not started","start":period["start_date"],"expiry":period["expiry_date"],"days":(date.fromisoformat(period["start_date"])-day).days}
    expired = [p for p in periods if p["expiry_date"] < day.isoformat()]
    if expired:
        period = max(expired, key=lambda p: p["expiry_date"])
        return {"status":"Expired","start":period["start_date"],"expiry":period["expiry_date"],"days":(date.fromisoformat(period["expiry_date"])-day).days}
    return {"status":"No membership","start":"","expiry":"","days":None}


def next_membership_start(app, member_id):
    periods = [p for p in app.extensions["storage"].read("memberships.csv")
               if p["member_id"] == member_id and p["is_void"].lower() != "true"]
    day = today(app)
    if not periods:
        return day.isoformat()
    latest = max(date.fromisoformat(p["expiry_date"]) for p in periods)
    if latest >= day:
        return (latest + timedelta(days=1)).isoformat()
    return day.isoformat()


def payment_total_for_month(app):
    day = today(app)
    total = Decimal("0")
    prefix = day.strftime("%Y-%m")
    for row in app.extensions["storage"].read("payments.csv"):
        if row["is_void"].lower() != "true" and row["payment_date"].startswith(prefix):
            total += Decimal(row["amount"])
    return total


def audit(app, event_type, member_id="", details=""):
    storage = app.extensions["storage"]
    rows = storage.read("audit_log.csv")
    rows.append({
        "event_id": uuid.uuid4().hex[:12].upper(),
        "event_type": event_type,
        "member_id": member_id,
        "details": details,
        "created_at": timestamp(app),
    })
    storage.write("audit_log.csv", rows)
