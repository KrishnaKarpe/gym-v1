"""Populate the local CSV files with clearly marked optional LifeFit demo data."""
import os
from datetime import date, timedelta
from app.storage import CSVStorage
from app.utils import timestamp


DATA_DIR = os.path.abspath(os.getenv("DATA_DIR", "data"))
BACKUP_DIR = os.path.abspath(os.getenv("BACKUP_DIR", "backups"))
storage = CSVStorage(DATA_DIR, BACKUP_DIR)

names = [
    "Shambhaji", "Mithu", "Avinash 100", "Anurag", "Rohan Hebane",
    "Pranay Ambad", "Tolar", "Dineli", "Kalvaji", "Sandeep",
    "Krishna", "Vishnu", "Salvi Rohit", "Darshi", "Anurag Kumar",
    "Rohit", "Akshay Rathod", "Deepak Kurenad", "Pawan Kun", "Tufail",
]

today = date.today()
now = timestamp(type("App", (), {"config": {"APP_TIMEZONE": "UTC"}})())
club_ids = ["CLUB-ELITE", "CLUB-STANDARD"]
tag_ids = ["TAG-MORNING", "TAG-EVENING", "TAG-STUDENT", "TAG-PT"]

members = []
payments = []
memberships = []
attendance = []
member_tags = []

existing = storage.read("members.csv")
existing_names = {row["full_name"].casefold() for row in existing}

for index, name in enumerate(names, start=1):
    if name.casefold() in existing_names:
        continue
    member_id = f"MEM-DEMO-{index:03d}"
    club_id = club_ids[index % 2]
    status = "inactive" if index in {3, 8, 14, 17} else "active"
    join_date = (today - timedelta(days=180 + index * 7)).isoformat()
    members.append({
        "member_id": member_id,
        "full_name": name,
        "phone": f"900000{index:04d}",
        "join_date": join_date,
        "member_status": status,
        "club_type_id": club_id,
        "notes": "Optional demo member",
        "is_archived": "false",
        "created_at": now,
        "updated_at": now,
    })
    tag_id = tag_ids[index % len(tag_ids)]
    member_tags.append({
        "member_id": member_id,
        "tag_id": tag_id,
        "created_at": now,
    })
    payment_id = f"PAY-DEMO-{index:03d}"
    start = today - timedelta(days=20 + (index % 5))
    expiry = start + timedelta(days=30)
    payments.append({
        "payment_id": payment_id,
        "member_id": member_id,
        "payment_date": start.isoformat(),
        "amount": f"{1500 if club_id == 'CLUB-STANDARD' else 2500:.2f}",
        "payment_method": ["Cash", "UPI", "Card"][index % 3],
        "transaction_reference": "",
        "notes": "Optional demo payment",
        "is_void": "false",
        "void_reason": "",
        "created_at": now,
    })
    memberships.append({
        "membership_id": f"MSH-DEMO-{index:03d}",
        "member_id": member_id,
        "payment_id": payment_id,
        "start_date": start.isoformat(),
        "expiry_date": expiry.isoformat(),
        "is_void": "false",
        "created_at": now,
    })
    for offset in (0, 2, 5):
        attendance.append({
            "attendance_id": f"ATT-DEMO-{index:03d}-{offset}",
            "member_id": member_id,
            "attendance_date": (today - timedelta(days=offset)).isoformat(),
            "check_in_time": "06:30" if index % 2 else "18:15",
            "notes": "Optional demo attendance",
            "source": "demo",
            "import_batch_id": "DEMO-SEED",
            "created_at": now,
        })

tags = storage.read("tags.csv")
new_tags = [
    ("TAG-MORNING", "Morning Batch"),
    ("TAG-EVENING", "Evening Batch"),
    ("TAG-STUDENT", "Student"),
    ("TAG-PT", "Personal Training"),
]
tag_map = {row["tag_id"]: row for row in tags}
for tag_id, name in new_tags:
    if tag_id not in tag_map:
        tags.append({"tag_id":tag_id,"name":name,"is_active":"true","created_at":now,"updated_at":now})

existing_tags = {row["member_id"]: row for row in storage.read("member_tags.csv")}
new_member_tags = storage.read("member_tags.csv")
for row in member_tags:
    key = (row["member_id"], row["tag_id"])
    if not any((r["member_id"], r["tag_id"]) == key for r in new_member_tags):
        new_member_tags.append(row)

storage.write_many({
    "members.csv": existing + members,
    "payments.csv": storage.read("payments.csv") + payments,
    "memberships.csv": storage.read("memberships.csv") + memberships,
    "attendance.csv": storage.read("attendance.csv") + attendance,
    "tags.csv": tags,
    "member_tags.csv": new_member_tags,
})

print(f"Added {len(members)} demo members. Existing names were skipped.")
