"""SQLite online snapshots and encrypted backup/restore with GnuPG."""

import os
import re
import sqlite3
import subprocess
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

BACKUP_NAME = re.compile(r"familyos-\d{8}T\d{12}Z\.sqlite3\.gpg")


class OperationsError(Exception):
    pass


def verify_database(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        checks = connection.execute("PRAGMA quick_check").fetchall()
        if checks != [("ok",)] or connection.execute("PRAGMA foreign_key_check").fetchone():
            raise OperationsError("Pemeriksaan integritas SQLite gagal.")
        expected = {"users", "wallets", "transactions", "audit_logs", "pending_confirmations"}
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not expected <= tables:
            raise OperationsError("Skema SQLite FamilyOS tidak ditemukan.")


def gpg(*options):
    result = subprocess.run(
        ["gpg", "--batch", "--no-tty", *options],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=180, check=False,
    )
    if result.returncode:
        raise OperationsError("Operasi GnuPG gagal. Periksa keyring dan aksesnya.")


def backup(database, destination, recipient, retention_days):
    if not destination.is_dir() or not recipient or not 1 <= retention_days <= 3650:
        raise OperationsError("Periksa tujuan backup, penerima GnuPG, dan masa retensi.")
    now = datetime.now(UTC)
    target = destination / f"familyos-{now:%Y%m%dT%H%M%S%fZ}.sqlite3.gpg"
    with TemporaryDirectory(prefix=".familyos-backup-", dir=destination) as encrypted:
        ciphertext = Path(encrypted) / "snapshot.gpg"
        # Keep the plaintext snapshot beside the source, outside the offsite destination.
        with TemporaryDirectory(prefix=".familyos-snapshot-", dir=database.resolve().parent) as local:
            snapshot = Path(local) / "snapshot.sqlite3"
            source_uri = database.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(source_uri, uri=True)) as source, closing(sqlite3.connect(snapshot)) as copy:
                source.backup(copy)
            verify_database(snapshot)
            gpg("--recipient", recipient, "--output", str(ciphertext), "--encrypt", str(snapshot))
        _publish(ciphertext, target)
    cutoff = now - timedelta(days=retention_days)
    for path in destination.iterdir():
        if not BACKUP_NAME.fullmatch(path.name) or path.is_symlink() or not path.is_file():
            continue
        timestamp = datetime.strptime(path.name, "familyos-%Y%m%dT%H%M%S%fZ.sqlite3.gpg").replace(tzinfo=UTC)
        if timestamp < cutoff:
            path.unlink()
    return target.name


def restore(archive, destination):
    if destination.exists() or any(
        Path(str(destination) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")
    ):
        raise OperationsError("Pulihkan ke nama basis data baru.")
    with TemporaryDirectory(prefix=".familyos-restore-", dir=destination.resolve().parent) as local:
        snapshot = Path(local) / "snapshot.sqlite3"
        gpg("--output", str(snapshot), "--decrypt", str(archive.resolve()))
        verify_database(snapshot)
        _publish(snapshot, destination)


def _publish(source, target):
    source.chmod(0o600)
    with source.open("rb") as handle:
        os.fsync(handle.fileno())
    os.link(source, target)
    directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
