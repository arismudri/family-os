from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
from secrets import compare_digest, token_urlsafe
import sqlite3
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from .db import Database, MAX_ID


JAKARTA = ZoneInfo("Asia/Jakarta")
MAX_AMOUNT = 10**12
CONFIRMATION_TTL = timedelta(minutes=15)
EDIT_PROMPT_FIELDS = {"amount", "category", "note"}
TRANSACTION_KEYS = {
    "type", "wallet", "from_wallet", "to_wallet", "amount", "category", "date",
    "merchant", "note", "items", "receipt", "currency",
}
ITEM_KEYS = {"raw_name", "name", "quantity", "unit", "unit_price", "total", "confidence", "category"}
RECEIPT_AMOUNTS = ("subtotal", "discount", "tax", "shipping", "fees")
RECEIPT_KEYS = {*RECEIPT_AMOUNTS, "checksum", "extraction_status"}
MONTHS = dict(zip(
    "januari februari maret april mei juni juli agustus september oktober november desember".split(),
    range(1, 13),
    strict=True,
))


class FinanceError(ValueError):
    def __init__(self, code: str, user_message: str):
        super().__init__(user_message)
        self.code = code
        self.user_message = user_message


@dataclass(frozen=True, slots=True)
class Context:
    """Identitas dari ingress tepercaya. Model hanya mengisi data transaksi."""

    actor_id: int
    chat_id: int
    chat_type: str
    message_id: int | None = None


def parse_amount(value: object, *, allow_zero: bool = False) -> int:
    error = FinanceError("INVALID_AMOUNT", "Nominal harus berupa rupiah bulat yang valid.")
    if type(value) is int:
        rupiah = value
    elif isinstance(value, str) and len(value) <= 40:
        value = re.sub(r"^rp\.?\s*", "", value.strip().casefold())
        match = re.fullmatch(r"([0-9.,]+)\s*(rb|ribu|k|jt|juta)?", value)
        if not match:
            raise error
        number, suffix = match.groups()
        if re.fullmatch(r"[0-9]+", number):
            normalized = number
        elif re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]+)?", number):
            normalized = number.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"[0-9]+,[0-9]+", number):
            normalized = number.replace(",", ".")
        else:
            raise error
        factors = {"rb": 1000, "ribu": 1000, "k": 1000, "jt": 10**6, "juta": 10**6, None: 1}
        numerator, denominator = Decimal(normalized).as_integer_ratio()
        rupiah, remainder = divmod(numerator * factors[suffix], denominator)
        if remainder:
            raise error
    else:
        raise error
    if not (0 if allow_zero else 1) <= rupiah <= MAX_AMOUNT:
        raise error
    return rupiah


def parse_date(value: object, today: date) -> date:
    if value is None or (isinstance(value, str) and value.strip().casefold() == "hari ini"):
        return today
    if isinstance(value, str) and len(value) <= 40:
        value = value.strip().casefold()
        if value == "kemarin":
            return today - timedelta(days=1)
        try:
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                return date.fromisoformat(value)
            numeric = re.fullmatch(r"([0-9]{1,2})([/\-])([0-9]{1,2})\2([0-9]{4})", value)
            if numeric:
                day, _, month, year = numeric.groups()
                return date(int(year), int(month), int(day))
            named = re.fullmatch(r"([0-9]{1,2})\s+([a-z]+)\s+([0-9]{4})", value)
            if named and named[2] in MONTHS:
                return date(int(named[3]), MONTHS[named[2]], int(named[1]))
        except ValueError:
            pass
    raise FinanceError("INVALID_DATE", "Tanggal tidak valid. Gunakan format YYYY-MM-DD.")


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _checked_data(value: object, allowed: set[str]) -> Mapping:
    if not isinstance(value, Mapping) or not value.keys() <= allowed:
        raise FinanceError("INVALID_INPUT", "Ada kolom pada data keuangan yang tidak dikenali.")
    return value


def _text(value: object, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > limit or any(
        ord(character) < 32 for character in value
    ):
        raise FinanceError("INVALID_INPUT", "Isi teks terlalu panjang atau memuat karakter yang tidak valid.")
    return value.strip() or None


def _decimal(value: object, *, confidence: bool = False) -> str | None:
    if value is None:
        return None
    if type(value) not in (str, int) or not re.fullmatch(r"[0-9]{1,10}(?:[.,][0-9]{1,9})?", str(value)):
        raise FinanceError("INVALID_ITEM", "Kuantitas atau tingkat keyakinan item tidak valid.")
    try:
        number = Decimal(str(value).replace(",", "."))
    except InvalidOperation:
        raise FinanceError("INVALID_ITEM", "Kuantitas atau tingkat keyakinan item tidak valid.") from None
    if (confidence and not 0 <= number <= 1) or (not confidence and not 0 < number <= 10**9):
        raise FinanceError("INVALID_ITEM", "Kuantitas atau tingkat keyakinan item tidak valid.")
    return format(number, "f")


def _optional_amount(value: object) -> int | None:
    return parse_amount(value, allow_zero=True) if value is not None else None


def _receipt_data(data: Mapping) -> tuple[list[dict], dict | None]:
    items = data.get("items", [])
    if not isinstance(items, list) or len(items) > 150:
        raise FinanceError("INVALID_ITEM", "Daftar item struk tidak valid atau terlalu panjang.")
    clean_items = []
    for item in items:
        item = _checked_data(item, ITEM_KEYS)
        clean_items.append({
            "raw_name": _text(item.get("raw_name"), 200),
            "name": _text(item.get("name"), 200),
            "quantity": _decimal(item.get("quantity")),
            "unit": _text(item.get("unit"), 40),
            "unit_price": _optional_amount(item.get("unit_price")),
            "total": _optional_amount(item.get("total")),
            "confidence": _decimal(item.get("confidence"), confidence=True),
            "category": _text(item.get("category"), 100),
        })

    receipt = data.get("receipt")
    if receipt is None and not clean_items:
        return clean_items, None
    receipt = _checked_data(receipt if receipt is not None else {}, RECEIPT_KEYS)
    checksum = _text(receipt.get("checksum"), 64)
    if checksum is not None and not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise FinanceError("INVALID_RECEIPT", "Identitas berkas struk tidak valid.")
    resolved_receipt = {
        name: _optional_amount(receipt.get(name)) for name in RECEIPT_AMOUNTS
    }
    resolved_receipt["checksum"] = checksum
    resolved_receipt["extraction_status"] = (
        _text(receipt.get("extraction_status"), 40) or "EXTRACTED"
    )
    return clean_items, resolved_receipt


def _receipt_warnings(summary: dict) -> list[str]:
    receipt = summary["receipt"]
    if receipt is None:
        return []
    warnings = []
    items = summary["items"]
    if not items:
        warnings.append("Rincian item struk belum terbaca.")
    for position, item in enumerate(items, 1):
        quantity = item["quantity"]
        price = item["unit_price"]
        total = item["total"]
        if not (item["name"] or item["raw_name"]) or None in (quantity, price, total):
            warnings.append(f"Rincian item ke-{position} perlu diperiksa.")
        elif Decimal(quantity) * price != total:
            warnings.append(f"Perkalian harga item ke-{position} berbeda dari total baris.")
    subtotal = receipt["subtotal"]
    if items and all(item["total"] is not None for item in items):
        line_sum = sum(item["total"] for item in items)
        if subtotal is not None and subtotal != line_sum:
            warnings.append("Subtotal struk berbeda dari jumlah total item.")
    if all(receipt[name] is not None for name in RECEIPT_AMOUNTS):
        expected = subtotal - receipt["discount"] + receipt["tax"] + receipt["shipping"] + receipt["fees"]
        if expected != summary["amount"]:
            warnings.append("Total struk berbeda dari subtotal setelah diskon, pajak, ongkir, dan biaya.")
    else:
        warnings.append("Sebagian komponen total struk belum diketahui.")
    return warnings


class Finance:
    def __init__(self, db: Database, clock: Callable[[], datetime] | None = None):
        self.db = db
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _actor(self, connection: sqlite3.Connection, ctx: Context, *, write: bool = False) -> sqlite3.Row:
        if (
            not isinstance(ctx, Context)
            or type(ctx.actor_id) is not int or not 0 < ctx.actor_id <= MAX_ID
            or type(ctx.chat_id) is not int or not -MAX_ID <= ctx.chat_id <= MAX_ID
            or ctx.chat_type not in ("private", "group", "supergroup")
            or (write and (type(ctx.message_id) is not int or not 0 < ctx.message_id <= MAX_ID))
        ):
            raise FinanceError("ACTOR_CONTEXT_REQUIRED", "Konteks Telegram yang terverifikasi diperlukan.")
        chat_type = "private" if ctx.chat_type == "private" else "group"
        actor = connection.execute("""
            SELECT users.id, users.display_name
            FROM users JOIN chats ON chats.telegram_chat_id = ? AND chats.type = ?
            WHERE users.telegram_user_id = ? AND users.active = 1 AND chats.allowed = 1
            AND (chats.type = 'group' OR chats.owner_user_id = users.id)
        """, (ctx.chat_id, chat_type, ctx.actor_id)).fetchone()
        if actor is None:
            raise FinanceError("ACCESS_DENIED", "Akses keuangan untuk pengguna atau chat ini tidak tersedia.")
        return actor

    def authorize(self, ctx: Context) -> dict:
        with self.db.connect() as connection:
            actor = self._actor(connection, ctx)
            return {"display_name": actor["display_name"]}

    def _wallet_list(
        self, connection: sqlite3.Connection, actor: sqlite3.Row, ctx: Context, *, record: bool = False
    ) -> list[sqlite3.Row]:
        return connection.execute("""
            SELECT wallets.id, wallets.code, wallets.label, wallets.currency,
                   wallet_permissions.can_view, wallet_permissions.can_record
            FROM wallets JOIN wallet_permissions ON wallet_permissions.wallet_id = wallets.id
            WHERE wallet_permissions.user_id = ? AND wallets.active = 1
            AND (? = 0 OR wallet_permissions.can_record = 1)
            AND (? = 1 OR wallet_permissions.can_view = 1)
            AND (? = 'private' OR wallets.owner_user_id IS NULL)
            ORDER BY wallets.owner_user_id IS NULL, wallets.code
        """, (actor["id"], record, record, ctx.chat_type)).fetchall()

    def wallets(self, ctx: Context) -> list[dict]:
        with self.db.connect() as connection:
            return [
                {key: wallet[key] for key in ("code", "label", "currency", "can_view", "can_record")}
                for wallet in self._wallet_list(connection, self._actor(connection, ctx), ctx)
            ]

    def categories(self, ctx: Context) -> list[dict]:
        with self.db.connect() as connection:
            self._actor(connection, ctx)
            return [dict(row) for row in connection.execute(
                "SELECT code, kind, label FROM categories ORDER BY kind, code"
            )]

    def _wallet(
        self, wallets: list[sqlite3.Row], code: object, *, required: bool = True
    ) -> sqlite3.Row | None:
        if code is None and not required:
            return None
        if code is None:
            raise FinanceError("WALLET_REQUIRED", "Pilih dompet atau kas yang akan digunakan.")
        code = _text(code, 100)
        for wallet in wallets:
            if code and code.casefold() in (wallet["code"].casefold(), wallet["label"].casefold()):
                return wallet
        raise FinanceError("WALLET_UNAVAILABLE", "Dompet tersebut tidak tersedia dalam chat ini.")

    def _category(self, connection: sqlite3.Connection, category: object, kind: str) -> str:
        if category is None:
            return "OTHER_EXPENSE" if kind == "EXPENSE" else "OTHER_INCOME"
        label = _text(category, 100)
        row = connection.execute("""
            SELECT code FROM categories
            WHERE (code = ? COLLATE NOCASE OR label = ? COLLATE NOCASE) AND kind = ?
        """, (label, label, kind)).fetchone()
        if row is None:
            raise FinanceError("INVALID_CATEGORY", "Kategori tidak cocok dengan jenis transaksi.")
        return row["code"]

    def _transaction_data(
        self, connection: sqlite3.Connection, actor: sqlite3.Row, ctx: Context, data: Mapping, now: datetime
    ) -> tuple[dict, list[dict], dict | None]:
        data = _checked_data(data, TRANSACTION_KEYS)
        kind = _text(data.get("type"), 20)
        kind = kind.upper() if kind else None
        if kind not in ("EXPENSE", "INCOME", "TRANSFER"):
            raise FinanceError("INVALID_TYPE", "Pilih pengeluaran, pemasukan, atau transfer internal.")
        if data.get("currency", "IDR") != "IDR":
            raise FinanceError("INVALID_CURRENCY", "Pencatatan hanya mendukung rupiah (IDR).")
        wallets = self._wallet_list(connection, actor, ctx, record=True)
        wallet = from_wallet = to_wallet = category = None
        if kind == "TRANSFER":
            if data.get("wallet") is not None or data.get("category") is not None:
                raise FinanceError("INVALID_TRANSFER", "Transfer memerlukan dompet asal dan tujuan.")
            from_wallet = self._wallet(wallets, data.get("from_wallet"))
            to_wallet = self._wallet(wallets, data.get("to_wallet"))
            if from_wallet["id"] == to_wallet["id"]:
                raise FinanceError("INVALID_TRANSFER", "Dompet asal dan tujuan harus berbeda.")
        else:
            if data.get("from_wallet") is not None or data.get("to_wallet") is not None:
                raise FinanceError("INVALID_WALLET", "Pemasukan atau pengeluaran hanya memakai satu dompet.")
            wallet = self._wallet(wallets, data.get("wallet"))
            category = self._category(connection, data.get("category"), kind)

        items, receipt = _receipt_data(data)
        if items and kind != "EXPENSE":
            raise FinanceError("INVALID_ITEM", "Item belanja hanya dapat disimpan sebagai pengeluaran.")
        for item in items:
            if item["category"] is not None:
                item["category"] = self._category(connection, item["category"], kind)
        transaction = {
            "type": kind,
            "wallet_id": wallet["id"] if wallet is not None else None,
            "from_wallet_id": from_wallet["id"] if from_wallet is not None else None,
            "to_wallet_id": to_wallet["id"] if to_wallet is not None else None,
            "amount": parse_amount(data.get("amount")),
            "category_code": category,
            "merchant": _text(data.get("merchant"), 200),
            "effective_date": parse_date(data.get("date"), now.astimezone(JAKARTA).date()).isoformat(),
            "note": _text(data.get("note"), 500),
            "source": "RECEIPT" if receipt is not None else "TEXT",
        }
        return transaction, items, receipt

    def _audit(
        self, connection: sqlite3.Connection, actor_id: str, action: str, transaction_id: str,
        at: str, *, before: dict | None = None, after: dict | None = None
    ) -> None:
        connection.execute("""
            INSERT INTO audit_logs
                (id, actor_id, action, entity_id, before_metadata, after_metadata, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            str(uuid4()), actor_id, action, transaction_id,
            json.dumps(before) if before else None, json.dumps(after) if after else None, at,
        ))

    def _new_pending(
        self,
        connection: sqlite3.Connection,
        actor: sqlite3.Row,
        ctx: Context,
        data: Mapping,
        now: datetime,
        *,
        request_kind: str,
        request_target: str | None = None,
        correction_of: str | None = None,
        revision: int = 1,
    ) -> dict:
        transaction, items, receipt = self._transaction_data(connection, actor, ctx, data, now)
        transaction_id = str(uuid4())
        at = _stamp(now)
        connection.execute("""
            INSERT INTO transactions (
                id, type, wallet_id, from_wallet_id, to_wallet_id, amount, category_code,
                merchant, effective_date, note, source, status, created_by, chat_id, message_id,
                created_at, correction_of, revision, request_kind, request_target
            ) VALUES (
                :id, :type, :wallet_id, :from_wallet_id, :to_wallet_id, :amount, :category_code,
                :merchant, :effective_date, :note, :source, 'PENDING', :created_by, :chat_id,
                :message_id, :created_at, :correction_of, :revision, :request_kind, :request_target
            )
        """, {
            **transaction, "id": transaction_id, "created_by": actor["id"], "chat_id": ctx.chat_id,
            "message_id": ctx.message_id, "created_at": at, "correction_of": correction_of,
            "revision": revision, "request_kind": request_kind, "request_target": request_target,
        })
        connection.executemany("""
            INSERT INTO transaction_items (
                id, transaction_id, position, raw_name, name, quantity, unit, unit_price, total, confidence,
                category_code
            ) VALUES (
                :id, :transaction_id, :position, :raw_name, :name, :quantity, :unit, :unit_price, :total,
                :confidence, :category
            )
        """, (
            {**item, "id": str(uuid4()), "transaction_id": transaction_id, "position": position}
            for position, item in enumerate(items)
        ))
        if receipt is not None:
            connection.execute("""
                INSERT INTO receipts (
                    id, transaction_id, checksum, extraction_status, subtotal, discount, tax, shipping,
                    fees, created_at
                ) VALUES (
                    :id, :transaction_id, :checksum, :extraction_status, :subtotal, :discount, :tax,
                    :shipping, :fees, :created_at
                )
            """, {**receipt, "id": str(uuid4()), "transaction_id": transaction_id, "created_at": at})
        token = token_urlsafe(24)
        connection.execute(
            "UPDATE pending_confirmations SET token = NULL WHERE token IS NOT NULL AND expires_at <= ?",
            (at,),
        )
        connection.execute("""
            INSERT INTO pending_confirmations (
                transaction_id, actor_id, chat_id, token_hash, token, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?)
        """, (
            transaction_id, actor["id"], ctx.chat_id, sha256(token.encode("ascii")).digest(),
            token, _stamp(now + CONFIRMATION_TTL),
        ))
        self._audit(
            connection, actor["id"], request_kind, transaction_id, at,
            after={"status": "PENDING", "revision": revision},
        )
        return self._pending_result(connection, transaction_id, at)

    def _pending_result(self, connection: sqlite3.Connection, transaction_id: str, at: str) -> dict:
        confirmation = connection.execute("""
            SELECT token, expires_at FROM pending_confirmations WHERE transaction_id = ?
        """, (transaction_id,)).fetchone()
        summary = self._summary(connection, transaction_id)
        token = None
        if summary["status"] == "PENDING" and confirmation["expires_at"] > at:
            token = confirmation["token"]
        warnings = _receipt_warnings(summary)
        similar = connection.execute("""
            SELECT 1 FROM transactions pending
            JOIN transactions existing ON existing.id <> pending.id
                AND existing.created_by = pending.created_by AND existing.chat_id = pending.chat_id
                AND existing.effective_date = pending.effective_date
                AND existing.amount = pending.amount AND existing.type = pending.type
                AND existing.wallet_id IS pending.wallet_id
                AND existing.from_wallet_id IS pending.from_wallet_id
                AND existing.to_wallet_id IS pending.to_wallet_id
                AND existing.merchant IS pending.merchant AND existing.note IS pending.note
            WHERE pending.id = ? AND pending.request_kind = 'PREPARE'
                AND existing.status = 'CONFIRMED' AND existing.superseded_by IS NULL LIMIT 1
        """, (transaction_id,)).fetchone()
        if similar:
            warnings.append("Ada transaksi yang mirip di tanggal yang sama. Periksa sebelum mengonfirmasi.")
        return {
            "pending_id": transaction_id, "token": token, "expiry": confirmation["expires_at"],
            "summary": summary, "warnings": warnings,
        }

    def _replay_prepare(
        self, connection: sqlite3.Connection, ctx: Context, actor: sqlite3.Row, at: str,
        request_kind: str, request_target: str | None = None
    ) -> dict | None:
        existing = connection.execute("""
            SELECT id, created_by, request_kind, request_target FROM transactions
            WHERE chat_id = ? AND message_id = ?
        """, (ctx.chat_id, ctx.message_id)).fetchone()
        if existing is None:
            return None
        if (
            existing["created_by"] != actor["id"] or existing["request_kind"] != request_kind
            or existing["request_target"] != request_target
        ):
            raise FinanceError("SOURCE_CONFLICT", "Pesan Telegram ini sudah dipakai untuk pencatatan lain.")
        self._require_record_access(connection, actor, ctx, existing["id"])
        return self._pending_result(connection, existing["id"], at)

    def prepare(self, ctx: Context, data: Mapping) -> dict:
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, ctx, write=True)
            now = self.clock()
            replay = self._replay_prepare(connection, ctx, actor, _stamp(now), "PREPARE")
            if replay is not None:
                return replay
            return self._new_pending(connection, actor, ctx, data, now, request_kind="PREPARE")

    def replay_prepare(self, ctx: Context) -> dict | None:
        with self.db.connect() as connection:
            actor = self._actor(connection, ctx, write=True)
            replay = self._replay_prepare(connection, ctx, actor, _stamp(self.clock()), "PREPARE")
            if replay is not None and replay["token"] is None:
                raise FinanceError("SOURCE_ALREADY_PROCESSED", "Pesan ini sudah diproses. Kirim pesan baru untuk pencatatan baru.")
            return replay

    def wallet_draft(self, ctx: Context, data: Mapping | None = None) -> list[dict]:
        # Reuse the existing receipt draft table for expense messages from either input.
        with self.db.connect(write=data is not None) as connection:
            actor = self._actor(connection, ctx, write=True)
            now = self.clock()
            at = _stamp(now)
            if data is not None:
                connection.execute("""
                    UPDATE receipt_wallet_drafts SET payload = NULL WHERE expires_at <= ? AND payload IS NOT NULL
                """, (at,))
                connection.execute("""
                    INSERT INTO receipt_wallet_drafts (chat_id, message_id, actor_id, expires_at, payload)
                    VALUES (?, ?, ?, ?, ?) ON CONFLICT(chat_id, message_id) DO NOTHING
                """, (ctx.chat_id, ctx.message_id, actor["id"], _stamp(now + CONFIRMATION_TTL), json.dumps(data)))
            draft = connection.execute("""
                SELECT expires_at FROM receipt_wallet_drafts WHERE chat_id = ? AND message_id = ? AND actor_id = ?
            """, (ctx.chat_id, ctx.message_id, actor["id"])).fetchone()
            if draft is None:
                return []
            if draft["expires_at"] <= at:
                raise FinanceError("RECEIPT_DRAFT_EXPIRED", "Waktu memilih dompet habis. Kirim ulang pesan awal.")
            wallets = self._wallet_list(connection, actor, ctx, record=True)
            if not wallets:
                raise FinanceError("WALLET_UNAVAILABLE", "Tidak ada dompet yang dapat dipakai dalam chat ini.")
            return [{"code": wallet["code"], "label": wallet["label"]} for wallet in wallets]

    def select_wallet(self, ctx: Context, message_id: int, wallet: str) -> dict:
        source = Context(ctx.actor_id, ctx.chat_id, ctx.chat_type, message_id)
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, source, write=True)
            now = self.clock()
            at = _stamp(now)
            draft = connection.execute("""
                SELECT expires_at, payload FROM receipt_wallet_drafts
                WHERE chat_id = ? AND message_id = ? AND actor_id = ?
            """, (ctx.chat_id, message_id, actor["id"])).fetchone()
            if draft is None:
                raise FinanceError("RECEIPT_DRAFT_NOT_FOUND", "Draf pengeluaran tidak ditemukan di chat ini.")
            existing = self._replay_prepare(connection, source, actor, at, "PREPARE")
            if existing is not None:
                return existing
            if draft["payload"] is None or draft["expires_at"] <= at:
                raise FinanceError("RECEIPT_DRAFT_EXPIRED", "Waktu memilih dompet habis. Kirim ulang pesan awal.")
            data = json.loads(draft["payload"]) | {"wallet": wallet}
            result = self._new_pending(connection, actor, source, data, now, request_kind="PREPARE")
            connection.execute("""
                UPDATE receipt_wallet_drafts SET payload = NULL WHERE chat_id = ? AND message_id = ?
            """, (ctx.chat_id, message_id))
            return result

    def _owned_transaction(
        self, connection: sqlite3.Connection, actor: sqlite3.Row, ctx: Context, transaction_id: str,
        *, allow_short_id: bool = False,
    ) -> sqlite3.Row:
        if allow_short_id and isinstance(transaction_id, str) and re.fullmatch(r"[0-9a-fA-F]{8}", transaction_id):
            matches = connection.execute("""
                SELECT * FROM transactions WHERE id GLOB ? AND chat_id = ? AND created_by = ?
                LIMIT 2
            """, (transaction_id.lower() + "-*", ctx.chat_id, actor["id"])).fetchall()
            if len(matches) > 1:
                raise FinanceError("AMBIGUOUS_TRANSACTION_ID", "Ada beberapa transaksi dengan ID itu. Gunakan ID lengkap.")
            if matches:
                return matches[0]
        if not isinstance(transaction_id, str) or len(transaction_id) != 36:
            raise FinanceError("TRANSACTION_NOT_FOUND", "Transaksi tidak ditemukan di chat ini.")
        try:
            transaction_id = str(UUID(transaction_id))
        except ValueError:
            raise FinanceError("TRANSACTION_NOT_FOUND", "Transaksi tidak ditemukan di chat ini.") from None
        transaction = connection.execute("""
            SELECT * FROM transactions WHERE id = ? AND chat_id = ? AND created_by = ?
        """, (transaction_id, ctx.chat_id, actor["id"])).fetchone()
        if transaction is None:
            raise FinanceError("TRANSACTION_NOT_FOUND", "Transaksi tidak ditemukan di chat ini.")
        return transaction

    def _require_record_access(
        self, connection: sqlite3.Connection, actor: sqlite3.Row, ctx: Context, transaction_id: str
    ) -> None:
        transaction = self._owned_transaction(connection, actor, ctx, transaction_id)
        allowed = {wallet["id"] for wallet in self._wallet_list(connection, actor, ctx, record=True)}
        if not self._has_record_access(transaction, allowed):
            raise FinanceError("WALLET_UNAVAILABLE", "Dompet tersebut tidak tersedia dalam chat ini.")

    @staticmethod
    def _has_record_access(transaction: sqlite3.Row, allowed: set[str]) -> bool:
        wallet_ids = {transaction["wallet_id"], transaction["from_wallet_id"], transaction["to_wallet_id"]}
        return (wallet_ids - {None}) <= allowed

    def confirm(self, ctx: Context, pending_id: str, token: str) -> dict:
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}", token):
            raise FinanceError("INVALID_TOKEN", "Token konfirmasi tidak valid.")
        token_hash = sha256(token.encode("ascii")).digest()
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, ctx, write=True)
            transaction = self._owned_transaction(connection, actor, ctx, pending_id)
            pending_id = transaction["id"]
            self._require_record_access(connection, actor, ctx, pending_id)
            confirmation = connection.execute("""
                SELECT * FROM pending_confirmations
                WHERE transaction_id = ? AND actor_id = ? AND chat_id = ?
            """, (pending_id, actor["id"], ctx.chat_id)).fetchone()
            if confirmation is None or not compare_digest(confirmation["token_hash"], token_hash):
                raise FinanceError("INVALID_TOKEN", "Token konfirmasi tidak valid.")
            if confirmation["used_at"] is not None and transaction["status"] == "CONFIRMED":
                return self._summary(connection, pending_id)
            if transaction["status"] != "PENDING":
                raise FinanceError("NOT_PENDING", "Transaksi ini sudah tidak menunggu konfirmasi.")
            at = _stamp(self.clock())
            if confirmation["expires_at"] <= at:
                raise FinanceError("TOKEN_EXPIRED", "Token kedaluwarsa. Ajukan transaksi yang baru.")
            previous = transaction["correction_of"]
            if previous is not None:
                self._require_record_access(connection, actor, ctx, previous)
                superseded = connection.execute("""
                    UPDATE transactions SET superseded_by = ?
                    WHERE id = ? AND status = 'CONFIRMED' AND superseded_by IS NULL
                """, (pending_id, previous))
                if superseded.rowcount != 1:
                    raise FinanceError("REVISION_CONFLICT", "Transaksi ini sudah memiliki revisi yang lebih baru.")
                self._audit(
                    connection, actor["id"], "SUPERSEDE", previous, at,
                    before={"revision": transaction["revision"] - 1},
                    after={"superseded_by": pending_id},
                )
            connection.execute("""
                UPDATE transactions SET status = 'CONFIRMED', confirmed_by = ?, confirmed_at = ?
                WHERE id = ? AND status = 'PENDING'
            """, (actor["id"], at, pending_id))
            connection.execute("""
                UPDATE pending_confirmations SET used_at = ?, token = NULL
                WHERE transaction_id = ? AND used_at IS NULL
            """, (at, pending_id))
            self._audit(
                connection, actor["id"], "CONFIRM", pending_id, at,
                before={"status": "PENDING"}, after={"status": "CONFIRMED"},
            )
            return self._summary(connection, pending_id)

    def _cancel_pending(
        self, connection: sqlite3.Connection, actor_id: str, pending_id: str, at: str,
        *, replacement: str | None = None
    ) -> None:
        connection.execute("""
            UPDATE transactions SET status = 'CANCELLED', superseded_by = ?
            WHERE id = ? AND status = 'PENDING'
        """, (replacement, pending_id))
        connection.execute(
            "UPDATE pending_confirmations SET token = NULL WHERE transaction_id = ?", (pending_id,)
        )
        self._audit(
            connection, actor_id, "CANCEL", pending_id, at,
            before={"status": "PENDING"}, after={"status": "CANCELLED", "replacement": replacement},
        )

    def cancel(self, ctx: Context, pending_id: str) -> dict:
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, ctx, write=True)
            transaction = self._owned_transaction(connection, actor, ctx, pending_id)
            pending_id = transaction["id"]
            if transaction["status"] == "CONFIRMED":
                raise FinanceError("NOT_PENDING", "Transaksi tercatat hanya bisa diperbarui melalui koreksi.")
            if transaction["status"] == "PENDING":
                self._cancel_pending(connection, actor["id"], pending_id, _stamp(self.clock()))
            return {"id": pending_id, "status": "CANCELLED"}

    def _changes(
        self, ctx: Context, transaction_id: str, data: Mapping, *, request_kind: str
    ) -> dict:
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, ctx, write=True)
            transaction = self._owned_transaction(connection, actor, ctx, transaction_id, allow_short_id=True)
            return self._apply_changes(connection, actor, ctx, transaction, data, request_kind, self.clock())

    def _require_change_target(
        self, connection: sqlite3.Connection, actor: sqlite3.Row, ctx: Context, transaction: sqlite3.Row,
        request_kind: str,
    ) -> None:
        self._require_record_access(connection, actor, ctx, transaction["id"])
        expected = "PENDING" if request_kind == "EDIT" else "CONFIRMED"
        if transaction["status"] != expected or transaction["superseded_by"] is not None:
            raise FinanceError("REVISION_CONFLICT", "Status transaksi ini tidak memungkinkan perubahan tersebut.")

    def _apply_changes(
        self, connection: sqlite3.Connection, actor: sqlite3.Row, ctx: Context, transaction: sqlite3.Row,
        data: Mapping, request_kind: str, now: datetime,
    ) -> dict:
        transaction_id = transaction["id"]
        replay = self._replay_prepare(connection, ctx, actor, _stamp(now), request_kind, transaction_id)
        if replay is not None:
            return replay
        self._require_change_target(connection, actor, ctx, transaction, request_kind)
        data = _checked_data(data, TRANSACTION_KEYS)
        if not data:
            raise FinanceError("INVALID_INPUT", "Tentukan data transaksi yang ingin diperbaiki.")
        summary = self._summary(connection, transaction_id)
        original = {name: summary[name] for name in TRANSACTION_KEYS}
        if data.get("type", summary["type"]) != summary["type"]:
            for key in ("wallet", "from_wallet", "to_wallet", "category"):
                original[key] = None
        editing = request_kind == "EDIT"
        revised = self._new_pending(
            connection, actor, ctx, {**original, **data}, now, request_kind=request_kind,
            request_target=transaction_id,
            correction_of=transaction["correction_of"] if editing else transaction_id,
            revision=transaction["revision"] if editing else transaction["revision"] + 1,
        )
        if editing:
            self._cancel_pending(
                connection, actor["id"], transaction_id, _stamp(now),
                replacement=revised["pending_id"],
            )
        return revised

    def get_change_target(self, ctx: Context, transaction_id: str, *, correction: bool) -> dict:
        request_kind = "CORRECT" if correction else "EDIT"
        with self.db.connect() as connection:
            actor = self._actor(connection, ctx, write=True)
            transaction = self._owned_transaction(connection, actor, ctx, transaction_id)
            self._require_change_target(connection, actor, ctx, transaction, request_kind)
            return self._summary(connection, transaction["id"])

    def create_edit_prompt(self, ctx: Context, transaction_id: str, *, correction: bool, field: str) -> str:
        if field not in EDIT_PROMPT_FIELDS:
            raise FinanceError("INVALID_INPUT", "Kolom perubahan tidak dikenal.")
        request_kind = "CORRECT" if correction else "EDIT"
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, ctx, write=True)
            transaction = self._owned_transaction(connection, actor, ctx, transaction_id)
            self._require_change_target(connection, actor, ctx, transaction, request_kind)
            if field == "category" and transaction["type"] == "TRANSFER":
                raise FinanceError("INVALID_CATEGORY", "Transfer internal tidak memiliki kategori.")
            now = self.clock()
            connection.execute("DELETE FROM telegram_edit_prompts WHERE expires_at <= ?", (_stamp(now),))
            reference = uuid4().hex
            connection.execute("""
                INSERT INTO telegram_edit_prompts (reference, transaction_id, chat_id, actor_id, request_kind,
                                                   field, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (reference, transaction["id"], ctx.chat_id, actor["id"], request_kind,
                  field, _stamp(now + CONFIRMATION_TTL)))
            return reference

    def bind_edit_prompt(self, ctx: Context, reference: str) -> None:
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, ctx, write=True)
            result = connection.execute("""
                UPDATE telegram_edit_prompts SET prompt_message_id = ?
                WHERE reference = ? AND chat_id = ? AND actor_id = ? AND expires_at > ?
                    AND (prompt_message_id IS NULL OR prompt_message_id = ?)
            """, (ctx.message_id, reference, ctx.chat_id, actor["id"], _stamp(self.clock()), ctx.message_id))
            if not result.rowcount:
                raise FinanceError("EDIT_PROMPT_EXPIRED", "Buka kembali tombol perubahan untuk mencoba lagi.")

    def apply_edit_prompt(self, ctx: Context, reference: str | int, value: str) -> dict:
        if not isinstance(value, str) or not value.strip():
            raise FinanceError("INVALID_INPUT", "Kirim nilai baru dalam balasan ke pesan bot.")
        with self.db.connect(write=True) as connection:
            actor = self._actor(connection, ctx, write=True)
            now = self.clock()
            prompt = connection.execute("""
                SELECT * FROM telegram_edit_prompts
                WHERE chat_id = ? AND actor_id = ? AND (reference = ? OR prompt_message_id = ?)
            """, (ctx.chat_id, actor["id"], reference if isinstance(reference, str) else None,
                  reference if type(reference) is int else None)).fetchone()
            if prompt is None or prompt["expires_at"] <= _stamp(now):
                raise FinanceError("EDIT_PROMPT_EXPIRED", "Permintaan perubahan tidak tersedia. Ketuk tombol perubahan lagi.")
            if prompt["reply_message_id"] not in (None, ctx.message_id):
                raise FinanceError("EDIT_PROMPT_USED", "Balasan ini sudah diproses. Buka ringkasan baru untuk mengubah lagi.")
            transaction = self._owned_transaction(connection, actor, ctx, prompt["transaction_id"])
            revised = self._apply_changes(
                connection, actor, ctx, transaction, {prompt["field"]: value}, prompt["request_kind"], now,
            )
            if prompt["reply_message_id"] is None:
                connection.execute("""
                    UPDATE telegram_edit_prompts SET reply_message_id = ? WHERE reference = ?
                """, (ctx.message_id, prompt["reference"]))
            return revised

    def edit_pending(self, ctx: Context, pending_id: str, data: Mapping) -> dict:
        return self._changes(ctx, pending_id, data, request_kind="EDIT")

    def prepare_correction(self, ctx: Context, transaction_id: str, data: Mapping) -> dict:
        return self._changes(ctx, transaction_id, data, request_kind="CORRECT")

    def _summary(self, connection: sqlite3.Connection, transaction_id: str) -> dict:
        row = connection.execute("""
            SELECT t.id, t.type, w.code AS wallet, w.label AS wallet_label,
                fw.code AS from_wallet, fw.label AS from_wallet_label,
                tw.code AS to_wallet, tw.label AS to_wallet_label,
                t.amount, t.currency, t.category_code AS category, categories.label AS category_label,
                t.effective_date AS date, t.merchant, t.note, t.source, t.status, t.revision,
                t.correction_of, t.superseded_by, users.display_name AS actor
            FROM transactions t
            LEFT JOIN wallets w ON w.id = t.wallet_id
            LEFT JOIN wallets fw ON fw.id = t.from_wallet_id
            LEFT JOIN wallets tw ON tw.id = t.to_wallet_id
            LEFT JOIN categories ON categories.code = t.category_code
            JOIN users ON users.id = t.created_by
            WHERE t.id = ?
        """, (transaction_id,)).fetchone()
        items = connection.execute("""
            SELECT raw_name, name, quantity, unit, unit_price, total, confidence, category_code AS category
            FROM transaction_items WHERE transaction_id = ? ORDER BY position
        """, (transaction_id,)).fetchall()
        receipt = connection.execute("""
            SELECT checksum, extraction_status, subtotal, discount, tax, shipping, fees
            FROM receipts WHERE transaction_id = ?
        """, (transaction_id,)).fetchone()
        return {**dict(row), "items": [dict(item) for item in items], "receipt": dict(receipt) if receipt else None}

    def _read_scope(
        self, connection: sqlite3.Connection, actor: sqlite3.Row, ctx: Context, wallet_scope: str | None
    ) -> tuple[sqlite3.Row | None, str, list]:
        wallets = self._wallet_list(connection, actor, ctx)
        if isinstance(wallet_scope, str) and wallet_scope.upper() in ("ALL", "FAMILY", "COMBINED"):
            wallet_scope = None
        wallet = self._wallet(wallets, wallet_scope, required=False)
        wallet_ids = [wallet["id"] for wallet in wallets]
        if not wallet_ids:
            return wallet, " AND 0", []
        # Placeholders depend solely on the number of accessible wallets.
        slots = ", ".join("?" for _ in wallet_ids)
        sql = f"""
            AND (
                t.wallet_id IN ({slots}) OR
                (t.from_wallet_id IN ({slots}) AND t.to_wallet_id IN ({slots}))
            )
        """
        parameters = wallet_ids * 3
        if ctx.chat_type == "private":
            sql += """
                AND (t.chat_id = ? OR (chats.type = 'group' AND chats.allowed = 1))
            """
            parameters.append(ctx.chat_id)
        else:
            sql += " AND t.chat_id = ?"
            parameters.append(ctx.chat_id)
        if wallet is not None:
            sql += " AND (t.wallet_id = ? OR t.from_wallet_id = ? OR t.to_wallet_id = ?)"
            parameters += [wallet["id"]] * 3
        return wallet, sql, parameters

    def recent(self, ctx: Context, wallet_scope: str | None = None, limit: int = 10) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 50:
            raise FinanceError("INVALID_LIMIT", "Pilih 1 sampai 50 transaksi.")
        with self.db.connect() as connection:
            actor = self._actor(connection, ctx)
            _, scope, parameters = self._read_scope(connection, actor, ctx, wallet_scope)
            allowed = {wallet["id"] for wallet in self._wallet_list(connection, actor, ctx, record=True)}
            identifiers = connection.execute(f"""
                SELECT t.id, t.chat_id, t.created_by, t.wallet_id, t.from_wallet_id, t.to_wallet_id
                FROM transactions t JOIN chats ON chats.telegram_chat_id = t.chat_id
                WHERE t.status = 'CONFIRMED' AND t.superseded_by IS NULL {scope}
                ORDER BY t.effective_date DESC, t.confirmed_at DESC, t.id DESC LIMIT ?
            """, (*parameters, limit))
            return [
                self._summary(connection, row["id"]) | {
                    "can_correct": row["chat_id"] == ctx.chat_id and row["created_by"] == actor["id"]
                    and self._has_record_access(row, allowed),
                }
                for row in identifiers
            ]

    def report(
        self, ctx: Context, wallet_scope: str | None = None, month: str | None = None,
        category: str | None = None
    ) -> dict:
        now = self.clock().astimezone(JAKARTA)
        if month is None:
            month = now.strftime("%Y-%m")
        if not isinstance(month, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
            raise FinanceError("INVALID_PERIOD", "Bulan laporan harus memakai format YYYY-MM.")
        try:
            start = date.fromisoformat(month + "-01")
            end = date(start.year + start.month // 12, start.month % 12 + 1, 1)
        except ValueError:
            raise FinanceError("INVALID_PERIOD", "Bulan laporan tidak valid.") from None
        with self.db.connect() as connection:
            actor = self._actor(connection, ctx)
            wallet, scope, parameters = self._read_scope(connection, actor, ctx, wallet_scope)
            category_label = None
            if category is not None:
                category = _text(category, 100)
                category_row = connection.execute("""
                    SELECT code, label FROM categories WHERE code = ? COLLATE NOCASE OR label = ? COLLATE NOCASE
                """, (category, category)).fetchone()
                if category_row is None:
                    raise FinanceError("INVALID_CATEGORY", "Kategori tidak ditemukan.")
                category = category_row["code"]
                category_label = category_row["label"]
                scope += " AND t.category_code = ?"
                parameters.append(category)
            wallet_id = wallet["id"] if wallet is not None else None
            where = f"""
                FROM transactions t JOIN chats ON chats.telegram_chat_id = t.chat_id
                WHERE t.status = 'CONFIRMED' AND t.superseded_by IS NULL
                AND t.effective_date >= ? AND t.effective_date < ? {scope}
            """
            period_bindings = (start.isoformat(), end.isoformat(), *parameters)
            totals = connection.execute(f"""
                SELECT
                    COALESCE(SUM(CASE WHEN t.type = 'INCOME' THEN t.amount END), 0) AS income,
                    COALESCE(SUM(CASE WHEN t.type = 'EXPENSE' THEN t.amount END), 0) AS expense,
                    COALESCE(SUM(CASE WHEN t.type = 'TRANSFER' AND t.to_wallet_id = ? THEN t.amount END), 0)
                        AS transfers_in,
                    COALESCE(SUM(CASE WHEN t.type = 'TRANSFER' AND t.from_wallet_id = ? THEN t.amount END), 0)
                        AS transfers_out
                {where}
            """, (wallet_id, wallet_id, *period_bindings)).fetchone()
            groups = connection.execute(f"""
                SELECT t.category_code AS category, t.type, SUM(t.amount) AS amount
                {where} AND t.category_code IS NOT NULL
                GROUP BY t.category_code, t.type ORDER BY t.category_code
            """, period_bindings).fetchall()
            return {
                "start_date": start.isoformat(), "end_date": (end - timedelta(days=1)).isoformat(),
                "wallet_scope": wallet["code"] if wallet is not None else "FAMILY",
                "wallet_label": wallet["label"] if wallet is not None else None,
                "category_label": category_label,
                "category": category, "currency": "IDR", "timezone": "Asia/Jakarta", **dict(totals),
                "net": totals["income"] + totals["transfers_in"] - totals["expense"] - totals["transfers_out"],
                "by_category": [dict(row) for row in groups],
            }
