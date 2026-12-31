"""Operator commands and the private Telegram subprocess."""

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from subprocess import SubprocessError
from uuid import uuid4
from zoneinfo import ZoneInfo

from .db import Database
from .finance import Finance
from .operations import OperationsError, backup, restore, verify_database
from .providers import MAX_IMAGE, JSONProvider, ProviderError
from .telegram import Telegram


def configured_provider(prefix):
    try:
        return JSONProvider.configured(prefix)
    except (ProviderError, ValueError):
        print(f"familyos: konfigurasi {prefix} tidak valid", file=sys.stderr)
        return None


def seed(db, single_user=False):
    actor_ids = [int(part) for part in os.environ["FAMILYOS_TELEGRAM_USERS"].split(",")]
    group_ids = [int(part) for part in os.environ.get("FAMILYOS_TELEGRAM_GROUPS", "").split(",") if part.strip()]
    names = ("Suami",) if single_user else ("Suami", "Istri")
    if len(actor_ids) != len(names):
        raise ValueError("Jumlah ID pengguna Telegram tidak sesuai mode inisialisasi.")
    if any(value >= 0 for value in group_ids):
        raise ValueError("ID grup Telegram harus negatif.")
    db.initialize()
    db.seed(list(zip(actor_ids, names, strict=True)), group_ids, single_user=single_user)


def telegram(db):
    max_input = (MAX_IMAGE * 4 // 3) + 32_768
    data = sys.stdin.buffer.read(max_input + 1)
    if len(data) > max_input:
        return 1
    request = json.loads(data)
    def record_usage(provider, model, input_tokens, output_tokens):
        with db.connect(write=True) as connection:
            connection.execute(
                """INSERT INTO provider_usage(id, provider, model, usage_date, input_tokens, output_tokens)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (uuid4().hex, provider, model, datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat(),
                 input_tokens, output_tokens),
            )

    text = configured_provider("AI")
    vision = configured_provider("VISION")
    for provider in (text, vision):
        if provider:
            provider.observe = record_usage
    handler = Telegram(Finance(db), text, vision)
    print(json.dumps(handler.respond(request), ensure_ascii=False))
    return 0


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path,
                        default=os.environ.get("FAMILYOS_DATABASE", "data/familyos.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    initialize = commands.add_parser("init")
    initialize.add_argument("--single-user-test", action="store_true",
                            help="Inisialisasi database uji dengan satu akun Telegram.")
    commands.add_parser("migrate", help="Terapkan migrasi ke database yang sudah diinisialisasi.")
    commands.add_parser("health")
    commands.add_parser("telegram")
    encrypt = commands.add_parser("backup")
    encrypt.add_argument("destination", type=Path)
    encrypt.add_argument("--retention-days", type=int, default=30)
    decrypt = commands.add_parser("restore")
    decrypt.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "init":
            args.database.parent.mkdir(parents=True, exist_ok=True)
            seed(Database(args.database), single_user=args.single_user_test)
            print("SQLite FamilyOS siap.")
        if args.command == "migrate":
            if not args.database.is_file():
                raise ValueError("Inisialisasi database terlebih dahulu.")
            Database(args.database).initialize()
        if args.command == "health":
            verify_database(args.database)
            print("SQLite FamilyOS sehat.")
        if args.command == "telegram":
            return telegram(Database(args.database))
        if args.command == "backup":
            print(backup(args.database, args.destination,
                         os.environ.get("FAMILYOS_BACKUP_RECIPIENT"), args.retention_days))
        if args.command == "restore":
            restore(args.archive, args.database)
            print("Backup FamilyOS dipulihkan dan diverifikasi.")
    except (OSError, ValueError, KeyError, sqlite3.Error, OperationsError, SubprocessError):
        if args.command == "telegram":
            # The private bridge logs only a generic operational status.
            print(json.dumps({"ok": False, "data": {}, "error_code": "SERVICE_UNAVAILABLE",
                              "user_message": "Layanan keuangan sementara tidak tersedia.",
                              "correlation_id": uuid4().hex}))
            return 0
        print(f"familyos: operasi {args.command} gagal. Periksa konfigurasi dan akses lokal.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
