"""SQLite storage for the Accounting App.

A drop-in replacement for the JSON loading/saving in data.py.
Everything else (account lists, validation, Ledger, Worksheet) is reused from data.py.

To turn it on, change ONE line in main.py:
    from data import DataMixin          ->   from data_sqlite import DataMixin
To turn it off again, change that line back. The old JSON file is never deleted.
"""
import os
import sqlite3
from datetime import datetime
from tkinter import messagebox

from constants import DATA_FILE
from data import DataMixin as JsonDataMixin

DB_FILE = os.path.splitext(DATA_FILE)[0] + ".db"   # accounting_data.db, beside accounting_data.json

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    debit       TEXT NOT NULL,
    credit      TEXT NOT NULL,
    amount      TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    adj         INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS custom_accounts (
    name TEXT PRIMARY KEY,
    type TEXT NOT NULL
);
"""


class DataMixin(JsonDataMixin):
    # ---------- loading ----------
    def load(self):
        # First run with the new database: copy the old JSON file in (if there is one).
        if not os.path.exists(DB_FILE) and os.path.exists(DATA_FILE):
            super().load()                    # reads and validates the JSON file
            if not self.load_failed:
                self.save()                   # writes it into the new database
            return

        self.load_failed = False
        self.load_skipped = False
        self.fixed_custom_types = []
        self.entries, self.custom = [], {}
        try:
            conn = sqlite3.connect(DB_FILE)
            try:
                conn.executescript(SCHEMA)
                rows = conn.execute(
                    "SELECT date, debit, credit, amount, description, adj FROM entries ORDER BY id"
                ).fetchall()
                custom = dict(conn.execute("SELECT name, type FROM custom_accounts").fetchall())
            finally:
                conn.close()
        except sqlite3.OperationalError as err:       # locked, no permission, ...
            messagebox.showerror("Cannot Open Database",
                                 f"Cannot open {DB_FILE}:\n{err}\n\n"
                                 "Close other programs using it and restart the app.\n"
                                 "Nothing will be saved until it opens.")
            self.load_failed = True
            return
        except sqlite3.DatabaseError as err:          # the file is damaged
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")
            kept = os.path.join(os.path.dirname(DB_FILE), f"accounting_data.unreadable.{stamp}.db")
            try:
                os.replace(DB_FILE, kept)             # keep the damaged copy, never delete it
            except OSError:
                pass
            messagebox.showerror("Database is Damaged",
                                 f"Cannot read accounting_data.db:\n{err}\n\n"
                                 "The damaged file was kept as:\n" + os.path.basename(kept) +
                                 "\n\nThe app will start with empty data. "
                                 "You can restore from the backups folder using Tools → Backup Manager.")
            return

        data = {"entries": [{"date": d, "debit": dr, "credit": cr, "amount": a, "desc": ds, "adj": bool(adj)}
                            for d, dr, cr, a, ds, adj in rows],
                "custom": custom}
        self.entries, self.custom, skipped = self._validate_data(data)   # same checks as before
        self.sync_custom_accounts()
        if skipped:
            messagebox.showwarning("Data Load Warning",
                                   f"{skipped} journal entr{'y' if skipped == 1 else 'ies'} "
                                   "were skipped due to invalid data.")

    # ---------- saving ----------
    def _backup_db(self):
        """Copy the database to backups/accounting_data.backup.<time>.db, keep the newest 20."""
        if not os.path.exists(DB_FILE):
            return
        backup_dir = os.path.join(os.path.dirname(DB_FILE), "backups")
        os.makedirs(backup_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")
        path = os.path.join(backup_dir, f"accounting_data.backup.{stamp}.db")
        src, dst = sqlite3.connect(DB_FILE), sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        self._cleanup_old_backups()

    def _cleanup_old_backups(self):
        """Keep only the 20 most recent backup files in the backups folder."""
        backup_dir = os.path.join(os.path.dirname(DB_FILE), "backups")
        if not os.path.exists(backup_dir):
            return
        backups = [f for f in os.listdir(backup_dir) if f.startswith("accounting_data.backup.") and f.endswith(".db")]
        backups.sort(reverse=True)  # Newest first
        for old_backup in backups[20:]:  # Keep only 20 most recent
            try:
                os.remove(os.path.join(backup_dir, old_backup))
            except OSError:
                pass

    def save(self):
        """Save to the database. Return True if saved, False if it failed (a dialog was shown)."""
        if getattr(self, "load_failed", False):
            messagebox.showerror("Not Saved",
                                 "The database could not be opened at startup, so nothing was saved "
                                 "to protect your existing data.\nRestart the app.")
            return False
        try:
            try:
                self._backup_db()                     # backup of the data as it is BEFORE this save
            except (OSError, sqlite3.Error):
                pass                                  # a failed backup should not block saving
            conn = sqlite3.connect(DB_FILE)
            try:
                conn.executescript(SCHEMA)
                with conn:                            # one transaction: all saved, or nothing changes
                    conn.execute("DELETE FROM entries")
                    conn.executemany(
                        "INSERT INTO entries (date, debit, credit, amount, description, adj) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        [(e["date"], e["debit"], e["credit"], e["amount"], e.get("desc", ""),
                          int(bool(e.get("adj")))) for e in self.entries])
                    conn.execute("DELETE FROM custom_accounts")
                    conn.executemany("INSERT INTO custom_accounts (name, type) VALUES (?, ?)",
                                     list(self.custom.items()))
            finally:
                conn.close()
            return True
        except (sqlite3.Error, OSError) as err:
            messagebox.showerror("Save Failed",
                                 f"Cannot save accounting data:\n{err}\n\n"
                                 "Check that the database file is not open in another program "
                                 "and that the disk has space.")
            return False