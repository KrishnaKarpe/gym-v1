# LifeFit Gym Manager

A local-only, single-administrator gym management application built with Flask, Jinja, CSV storage, and vanilla JavaScript/CSS.

## Requirements

- Python 3.10 or newer
- Windows, macOS, or Linux

## Setup

### Windows

```bat
cd C:\Users\S1154830\Desktop\gym-code-v1
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python main.py
```

### macOS / Linux

```bash
cd /path/to/gym-code-v1
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Open `http://127.0.0.1:5000`.

Administrator credentials:

- Username: `lifefitgym`
- Password: `Kris123`

## Configuration

The included `.env` is ready for local use. Copy `.env.example` to `.env` before changing settings.

- `ADMIN_USERNAME_B64`, `ADMIN_PASSWORD_B64`: Base64-encoded credentials.
- `SESSION_SECRET`: Random session secret.
- `DATA_DIR`: CSV data directory.
- `BACKUP_DIR`: Backup ZIP directory.
- `EXPIRY_WARNING_DAYS`: Warning period, default `5`.
- `SESSION_INACTIVITY_MINUTES`: Inactivity timeout, default `30`.
- `APP_TIMEZONE`: IANA timezone used for today and timestamps.
- `CURRENCY_LABEL`: Display label such as `₹` or `INR`.
- `HOST`, `PORT`, `DEBUG`: Local server settings.

Base64 is encoding, not encryption. Anyone who can read `.env` can decode the credentials. Keep the project and `.env` private and use operating-system permissions.

## Data and membership rules

CSV files are initialized in `data/`. Writes use an application-wide lock, temporary files, atomic replacement where supported, and backup copies. CSV storage is for local single-process use, not remote concurrency.

An optional 20-member demo dataset is included in the local CSV files. It contains names extracted from the supplied attendance sheet, demo payments, memberships, tags, and attendance records. The data is labeled as demo content and may be reviewed or removed before real operations.

To repeat the seed safely from an empty dataset:

```bash
python seed_demo.py
```

A membership is valid through its expiry date:

- **Not started**: today is before the start date.
- **Current**: today is within the period.
- **Expired**: today is after the expiry date.
- **Expiring soon**: current and within the configured warning period.
- **No membership**: no non-void period exists.

The app prefers a period covering today, then the nearest future period, then the latest expired period. Upcoming renewals do not hide current coverage. Adjacent coverage is combined for the effective expiry. Member active/inactive status is manual and independent of membership status.

## Attendance JSON import

Download the sample from **Attendance > Import JSON**. The JSON must be an array:

```json
[
  {
    "member_id": "MEM-123",
    "attendance_date": "2026-12-16",
    "check_in_time": "08:30",
    "notes": "Morning batch"
  },
  {
    "name": "Jane Doe",
    "attendance_date": "2026-12-16"
  }
]
```

Member IDs take precedence; unknown IDs never fall back to names. Name-only matching uses exact case-and-whitespace-normalized names. Ambiguous or unknown rows require manual selection or exclusion. Preview never writes attendance.

## Backups

Use **Settings > Create and download backup** for a manual ZIP. Restore requires administrator confirmation and validates all CSV schemas before coordinated restoration. The app creates a pre-restore backup. `.env` credentials are never stored in or restored from a backup.

Keep `data/` and `backups/` private.

## Tests

```bash
python -m pytest -q
```

## Troubleshooting

- Missing or malformed `.env`: verify all required values and restart.
- Corrupted CSV header: restore a backup or repair the named header exactly.
- Port conflict: change `PORT` in `.env`.
- Interrupted transaction: stop further writes and restore a verified backup or recover the transaction using the storage recovery method.
- CSV formula exports: spreadsheet exports prefix formula-like text to reduce formula injection while storage retains the original text.

## Limitations

CSV storage is intentionally simple, local, and single-process. It is not a distributed database and should not be placed on a network share. The application provides no external API or cloud synchronization.
