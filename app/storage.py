import csv
import io
import os
import shutil
import threading
import zipfile
from datetime import datetime


SCHEMAS = {
    "members.csv": ["member_id","full_name","phone","join_date","member_status","club_type_id","notes","is_archived","created_at","updated_at"],
    "payments.csv": ["payment_id","member_id","payment_date","amount","payment_method","transaction_reference","notes","is_void","void_reason","created_at"],
    "memberships.csv": ["membership_id","member_id","payment_id","start_date","expiry_date","is_void","created_at"],
    "attendance.csv": ["attendance_id","member_id","attendance_date","check_in_time","notes","source","import_batch_id","created_at"],
    "club_types.csv": ["club_type_id","name","is_active","created_at","updated_at"],
    "tags.csv": ["tag_id","name","is_active","created_at","updated_at"],
    "member_tags.csv": ["member_id","tag_id","created_at"],
    "import_history.csv": ["import_batch_id","source_filename","accepted_count","skipped_count","created_at"],
    "audit_log.csv": ["event_id","event_type","member_id","details","created_at"],
}


class StorageError(RuntimeError):
    pass


class CSVStorage:
    def __init__(self, data_dir, backup_dir):
        self.data_dir = os.path.abspath(data_dir)
        self.backup_dir = os.path.abspath(backup_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)
        self.lock = threading.RLock()
        self.initialize()
        self._validate_headers()
        self._recover_marker = os.path.join(self.data_dir, ".transaction.json")

    def initialize(self):
        with self.lock:
            for name, header in SCHEMAS.items():
                path = os.path.join(self.data_dir, name)
                if not os.path.exists(path):
                    with open(path, "w", newline="", encoding="utf-8") as f:
                        csv.DictWriter(f, fieldnames=header).writeheader()
            club_path = os.path.join(self.data_dir, "club_types.csv")
            with open(club_path, "r", newline="", encoding="utf-8") as f:
                club_rows = list(csv.DictReader(f))
            if not club_rows:
                now = datetime.now().astimezone().isoformat(timespec="seconds")
                self._write_unlocked("club_types.csv", [
                    {"club_type_id":"CLUB-ELITE","name":"Elite","is_active":"true","created_at":now,"updated_at":now},
                    {"club_type_id":"CLUB-STANDARD","name":"Standard","is_active":"true","created_at":now,"updated_at":now},
                ])

    def _validate_headers(self):
        for name, header in SCHEMAS.items():
            path = os.path.join(self.data_dir, name)
            with open(path, "r", newline="", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                try:
                    actual = next(reader)
                except StopIteration:
                    raise StorageError(f"CSV file {name} is empty")
            if actual != header:
                raise StorageError(f"Corrupted CSV header in {name}. Expected: {','.join(header)}")

    def read(self, name):
        with self.lock:
            self._validate_headers()
            path = os.path.join(self.data_dir, name)
            with open(path, "r", newline="", encoding="utf-8-sig") as f:
                return list(csv.DictReader(f))

    def _write_unlocked(self, name, rows):
        path = os.path.join(self.data_dir, name)
        header = SCHEMAS[name]
        backup_path = path + ".bak"
        if os.path.exists(path):
            shutil.copy2(path, backup_path)
        temp_path = path + ".tmp"
        try:
            with open(temp_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.replace(temp_path, path)
            except PermissionError:
                os.remove(path)
                os.replace(temp_path, path)
        except Exception:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            if os.path.exists(backup_path):
                shutil.copy2(backup_path, path)
            raise

    def write(self, name, rows):
        with self.lock:
            self._validate_headers()
            self._write_unlocked(name, rows)
    
    def write_many(self, changes):
        with self.lock:
            if os.path.exists(self._recover_marker):
                raise StorageError("An interrupted multi-file operation must be recovered before further writes.")
            self._validate_headers()
            marker = os.path.join(self.data_dir, ".transaction.json")
            with open(marker, "w", encoding="utf-8") as f:
                f.write("in-progress")
            backups = {}
            success = False
            try:
                for name, rows in changes.items():
                    path = os.path.join(self.data_dir, name)
                    backup = os.path.join(self.data_dir, name + ".transaction.bak")
                    shutil.copy2(path, backup)
                    backups[name] = backup
                    self._write_unlocked(name, rows)
                success = True
            except Exception:
                for name, backup in backups.items():
                    if os.path.exists(backup):
                        shutil.copy2(backup, os.path.join(self.data_dir, name))
                raise
            finally:
                if success and os.path.exists(marker):
                    os.remove(marker)
                for backup in backups.values():
                    if os.path.exists(backup):
                        os.remove(backup)

    def recovery_status(self):
        return os.path.exists(self._recover_marker)

    def recover_interrupted_transaction(self):
        with self.lock:
            if not os.path.exists(self._recover_marker):
                return False
            restored = False
            for name in SCHEMAS:
                backup = os.path.join(self.data_dir, name + ".transaction.bak")
                if os.path.exists(backup):
                    shutil.copy2(backup, os.path.join(self.data_dir, name))
                    os.remove(backup)
                    restored = True
            os.remove(self._recover_marker)
            return restored

    def create_backup(self, prefix="lifefit"):
        with self.lock:
            if os.path.exists(self._recover_marker):
                raise StorageError("Cannot back up while a multi-file transaction is interrupted.")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            path = os.path.join(self.backup_dir, f"{prefix}-{stamp}.zip")
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for name in SCHEMAS:
                    z.write(os.path.join(self.data_dir, name), arcname="data/" + name)
                manifest = "LifeFit Gym Manager\nschema-version=1\n"
                z.writestr("manifest.txt", manifest)
            return path

    def validate_backup(self, file_obj):
        file_obj.seek(0)
        try:
            with zipfile.ZipFile(file_obj) as z:
                names = set(z.namelist())
                if "manifest.txt" not in names:
                    return False, "Backup manifest is missing."
                manifest = z.read("manifest.txt").decode("utf-8", "replace")
                if "schema-version=1" not in manifest:
                    return False, "Unsupported backup manifest."
                for name, header in SCHEMAS.items():
                    member_name = "data/" + name
                    if member_name not in names:
                        return False, f"Backup is missing {name}."
                    text = z.read(member_name).decode("utf-8-sig")
                    reader = csv.reader(io.StringIO(text))
                    if next(reader, None) != header:
                        return False, f"Backup has a corrupted header in {name}."
                return True, "Backup is valid."
        except (zipfile.BadZipFile, UnicodeDecodeError):
            return False, "The uploaded file is not a valid backup."

    def restore_backup(self, file_obj):
        valid, message = self.validate_backup(file_obj)
        if not valid:
            raise StorageError(message)
        with self.lock:
            if os.path.exists(self._recover_marker):
                raise StorageError("Recover the interrupted transaction before restoring.")
            current_backup = self.create_backup("pre-restore")
            file_obj.seek(0)
            changes = {}
            with zipfile.ZipFile(file_obj) as z:
                for name in SCHEMAS:
                    text = z.read("data/" + name).decode("utf-8")
                    reader = csv.DictReader(io.StringIO(text))
                    changes[name] = list(reader)
            self.write_many(changes)
            return current_backup
