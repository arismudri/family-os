from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
from uuid import uuid4


WALLET_CODES = ("HUSBAND_PERSONAL", "WIFE_PERSONAL", "HOUSEHOLD_SHARED")
DEFAULT_CATEGORIES = (
    ("GROCERIES", "EXPENSE", "Sembako"),
    ("FOOD", "EXPENSE", "Makan dan minum"),
    ("TRANSPORT", "EXPENSE", "Transportasi"),
    ("BILLS", "EXPENSE", "Tagihan"),
    ("HEALTH", "EXPENSE", "Kesehatan"),
    ("EDUCATION", "EXPENSE", "Pendidikan"),
    ("OTHER_EXPENSE", "EXPENSE", "Pengeluaran lainnya"),
    ("SALARY", "INCOME", "Gaji"),
    ("OTHER_INCOME", "INCOME", "Pemasukan lainnya"),
)
MAX_ID = 2**63 - 1


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
        with self.connect(write=True) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY NOT NULL,
                    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            migrations = Path(__file__).with_name("migrations")
            for migration in sorted(migrations.glob("*.sql")):
                applied = connection.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = ?", (migration.name,)
                ).fetchone()
                if applied:
                    continue
                statement = ""
                for line in migration.read_text(encoding="utf-8").splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        connection.execute(statement)
                        statement = ""
                if statement.strip():
                    raise ValueError(f"Migrasi tidak lengkap: {migration.name}")
                connection.execute(
                    "INSERT INTO schema_migrations (version) VALUES (?)", (migration.name,)
                )

    def seed(
        self, users: Sequence[tuple[int, str]], group_ids: Sequence[int], *, single_user: bool = False
    ) -> None:
        roles = ("HUSBAND",) if single_user else ("HUSBAND", "WIFE")
        if len(users) != len(roles) or len({user_id for user_id, _ in users}) != len(roles):
            if single_user:
                raise ValueError("Uji satu pengguna memerlukan satu ID Telegram.")
            raise ValueError("Diperlukan dua ID pengguna Telegram yang berbeda.")
        if any(
            type(user_id) is not int or not 0 < user_id <= MAX_ID
            or not isinstance(name, str) or not 0 < len(name.strip()) <= 100
            for user_id, name in users
        ):
            raise ValueError("ID atau nama pengguna Telegram tidak valid.")
        if any(type(group_id) is not int or not -MAX_ID <= group_id < 0 for group_id in group_ids):
            raise ValueError("ID grup Telegram harus negatif.")

        with self.connect(write=True) as connection:
            if single_user and connection.execute("SELECT 1 FROM users WHERE role = 'WIFE'").fetchone():
                raise ValueError("Gunakan database uji terpisah untuk satu pengguna.")
            user_ids = []
            for role, (telegram_id, display_name) in zip(roles, users, strict=True):
                existing = connection.execute(
                    "SELECT id, telegram_user_id FROM users WHERE role = ?", (role,)
                ).fetchone()
                if existing and existing["telegram_user_id"] != telegram_id:
                    raise ValueError("Perubahan ID pada peran yang sudah terdaftar memerlukan migrasi.")
                user_id = existing["id"] if existing else str(uuid4())
                connection.execute("""
                    INSERT INTO users (id, telegram_user_id, role, display_name)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET display_name = excluded.display_name
                """, (user_id, telegram_id, role, display_name.strip()))
                connection.execute("""
                    INSERT INTO chats (telegram_chat_id, type, owner_user_id)
                    VALUES (?, 'private', ?) ON CONFLICT(telegram_chat_id) DO NOTHING
                """, (telegram_id, user_id))
                user_ids.append(user_id)

            connection.execute("UPDATE chats SET allowed = 0 WHERE type = 'group'")
            connection.executemany("""
                INSERT INTO chats (telegram_chat_id, type) VALUES (?, 'group')
                ON CONFLICT(telegram_chat_id) DO UPDATE SET allowed = 1
            """, ((group_id,) for group_id in set(group_ids)))

            personal = zip(WALLET_CODES[:len(user_ids)],
                           ("Dompet suami", "Dompet istri")[:len(user_ids)], user_ids, strict=True)
            wallets = [*personal, (WALLET_CODES[2], "Kas bersama", None)]
            for code, label, owner in wallets:
                wallet_id = str(uuid4())
                connection.execute("""
                    INSERT INTO wallets (id, code, label, owner_user_id) VALUES (?, ?, ?, ?)
                    ON CONFLICT(code) DO NOTHING
                """, (wallet_id, code, label, owner))
                wallet_id = connection.execute(
                    "SELECT id FROM wallets WHERE code = ?", (code,)
                ).fetchone()["id"]
                connection.executemany("""
                    INSERT INTO wallet_permissions (user_id, wallet_id, can_view, can_record)
                    VALUES (?, ?, 1, 1) ON CONFLICT(user_id, wallet_id) DO NOTHING
                """, ((user_id, wallet_id) for user_id in user_ids if owner in (None, user_id)))

            connection.executemany("""
                INSERT INTO categories (code, kind, label) VALUES (?, ?, ?)
                ON CONFLICT(code) DO NOTHING
            """, DEFAULT_CATEGORIES)
