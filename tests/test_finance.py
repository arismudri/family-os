from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from familyos.db import Database
from familyos.finance import Context, Finance, FinanceError, parse_amount, parse_date


HUSBAND = 111
WIFE = 222
GROUP = -100111
OTHER_GROUP = -100222
WALLETS = ("HUSBAND_PERSONAL", "WIFE_PERSONAL", "HOUSEHOLD_SHARED")


class ParsingTests(unittest.TestCase):
    def test_idr_shorthand_and_thousands(self):
        for raw, expected in (
            (78_000, 78_000), ("78rb", 78_000), ("1,5jt", 1_500_000),
            ("2 juta", 2_000_000), ("Rp. 78.500", 78_500),
            ("Rp 1.234.567,00", 1_234_567), ("0,125 ribu", 125), ("0,00", 0),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(parse_amount(raw, allow_zero=True), expected)
        for invalid in (
            True, 12.0, -12, "", "1e4", "1,2", "3,000.00", "Gratis", "1.0.0", 0,
            "1,000000000000000000000000000001jt",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(FinanceError):
                parse_amount(invalid)

    def test_indonesian_dates(self):
        today = date(2027, 1, 1)
        for raw, expected in (
            (None, today), ("hari ini", today), ("kemarin", date(2026, 12, 31)),
            ("1 Januari 2027", today), ("01/01/2027", today), ("01-01-2027", today),
            ("2027-01-01", today),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(parse_date(raw, today), expected)
        for invalid in ("30/02/2026", "Friday", "20270101", "01/01-2027"):
            with self.subTest(invalid=invalid), self.assertRaises(FinanceError):
                parse_date(invalid, today)


class FinanceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "finance.db"
        self.db = Database(self.path)
        self.db.initialize()
        self.users = [(HUSBAND, "Suami"), (WIFE, "Istri")]
        self.db.seed(self.users, [GROUP, OTHER_GROUP])
        self.now = datetime(2026, 12, 31, 18, tzinfo=timezone.utc)
        self.finance = Finance(self.db, lambda: self.now)

    def ctx(self, message=1, actor=HUSBAND, chat=None):
        if chat is None:
            chat = actor
        return Context(actor, chat, "supergroup" if chat < 0 else "private", message)

    def expense(self, wallet=WALLETS[0], **overrides):
        return {"type": "EXPENSE", "amount": "78rb", "wallet": wallet, **overrides}

    def confirm(self, ctx, prepared):
        return self.finance.confirm(ctx, prepared["pending_id"], prepared["token"])

    def test_seed_restart_migration_and_constraints(self):
        self.db.initialize()
        self.db.seed(self.users, [GROUP])
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], 3)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0], 3)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(FinanceError, "Akses"):
            self.finance.authorize(self.ctx(chat=OTHER_GROUP))
        with self.assertRaises(sqlite3.IntegrityError), self.db.connect(write=True) as connection:
            connection.execute("""
                INSERT INTO wallet_permissions VALUES ('missing', 'missing', 1, 1)
            """)

    def test_prepare_and_confirm_idempotency_across_restart(self):
        source = self.ctx()
        data = self.expense()
        self.assertIsNone(self.finance.replay_prepare(source))
        first = self.finance.prepare(source, data)
        self.assertEqual(first, self.finance.replay_prepare(source))
        self.assertEqual(self.finance.prepare(source, data), first)
        self.assertEqual(first["summary"]["status"], "PENDING")
        self.assertEqual(first["summary"]["category"], "OTHER_EXPENSE")
        self.assertEqual(first["summary"]["date"], "2027-01-01")
        self.assertEqual(first["summary"]["actor"], "Suami")
        self.assertEqual(self.finance.report(source)["expense"], 0)
        self.finance = Finance(Database(self.path), lambda: self.now)
        direct = self.confirm(self.ctx(2), first)
        repeated = self.confirm(self.ctx(3), first)
        self.assertEqual(direct, repeated)
        self.assertEqual(repeated["status"], "CONFIRMED")
        self.assertEqual(self.finance.report(source)["expense"], 78_000)
        self.assertEqual(self.finance.report(source, month="2026-12")["expense"], 0)
        with self.assertRaises(FinanceError) as error:
            self.finance.replay_prepare(source)
        self.assertEqual(error.exception.code, "SOURCE_ALREADY_PROCESSED")
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0], 2)
            confirmation = connection.execute("SELECT token, used_at FROM pending_confirmations").fetchone()
            self.assertIsNone(confirmation["token"])
            self.assertIsNotNone(confirmation["used_at"])

    def test_confirm_race_has_one_atomic_write(self):
        pending = self.finance.prepare(self.ctx(), self.expense())
        barrier = Barrier(2)

        def worker(message):
            barrier.wait(timeout=5)
            return self.confirm(self.ctx(message), pending)

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(worker, (2, 3)))
        self.assertEqual(outcomes[0], outcomes[1])
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("""
                SELECT COUNT(*) FROM audit_logs WHERE action = 'CONFIRM'
            """).fetchone()[0], 1)
        self.assertEqual(self.finance.report(self.ctx())["expense"], 78_000)

    def test_unauthorized_context_wallet_and_source_replay(self):
        for invalid in (None, self.ctx(actor=333), self.ctx(chat=-777), self.ctx(actor=WIFE, chat=HUSBAND)):
            with self.subTest(invalid=invalid), self.assertRaises(FinanceError):
                self.finance.authorize(invalid)
        for actor, chat, wallet in (
            (HUSBAND, HUSBAND, WALLETS[1]),
            (HUSBAND, GROUP, WALLETS[0]),
            (WIFE, GROUP, WALLETS[1]),
        ):
            with self.subTest(actor=actor, chat=chat), self.assertRaises(FinanceError) as error:
                self.finance.prepare(self.ctx(actor=actor, chat=chat), self.expense(wallet))
            self.assertEqual(error.exception.code, "WALLET_UNAVAILABLE")

        data = self.expense(WALLETS[2])
        group_message = self.ctx(chat=GROUP)
        pending = self.finance.prepare(group_message, data)
        for wrong_ctx in (self.ctx(2, actor=WIFE, chat=GROUP), self.ctx(2, chat=OTHER_GROUP), self.ctx(2)):
            with self.subTest(wrong_ctx=wrong_ctx), self.assertRaises(FinanceError):
                self.confirm(wrong_ctx, pending)
        with self.assertRaises(FinanceError) as conflict:
            self.finance.prepare(self.ctx(actor=WIFE, chat=GROUP), data)
        self.assertEqual(conflict.exception.code, "SOURCE_CONFLICT")
        with self.assertRaises(FinanceError) as error:
            self.finance.confirm(self.ctx(2, chat=GROUP), pending["pending_id"], "a" * 32)
        self.assertEqual(error.exception.code, "INVALID_TOKEN")
        self.assertEqual(self.confirm(self.ctx(3, chat=GROUP), pending)["status"], "CONFIRMED")

    def test_expiry_cancellation_and_fresh_token_after_edit(self):
        pending = self.finance.prepare(self.ctx(), self.expense())
        self.now += timedelta(minutes=15)
        with self.assertRaises(FinanceError) as error:
            self.confirm(self.ctx(2), pending)
        self.assertEqual(error.exception.code, "TOKEN_EXPIRED")
        cancelled = self.finance.cancel(self.ctx(3), pending["pending_id"])
        self.assertEqual(cancelled["status"], "CANCELLED")
        self.assertEqual(self.finance.cancel(self.ctx(4), pending["pending_id"]), cancelled)

        pending = self.finance.prepare(self.ctx(5), self.expense())
        revised = self.finance.edit_pending(self.ctx(6), pending["pending_id"], {"amount": "80rb"})
        self.assertNotEqual(pending["token"], revised["token"])
        self.assertEqual(revised, self.finance.edit_pending(self.ctx(6), pending["pending_id"], {"amount": "80rb"}))
        with self.assertRaises(FinanceError) as old:
            self.confirm(self.ctx(7), pending)
        self.assertEqual(old.exception.code, "NOT_PENDING")
        self.assertEqual(self.confirm(self.ctx(8), revised)["amount"], 80_000)

    def test_group_dm_and_other_group_visibility(self):
        for ctx, wallet, amount in (
            (self.ctx(1), WALLETS[2], 30_000),
            (self.ctx(1, actor=WIFE), WALLETS[1], 20_000),
            (self.ctx(1, chat=GROUP), WALLETS[2], 10_000),
            (self.ctx(1, chat=OTHER_GROUP), WALLETS[2], 40_000),
        ):
            prepared = self.finance.prepare(ctx, self.expense(wallet, amount=amount))
            self.confirm(Context(ctx.actor_id, ctx.chat_id, ctx.chat_type, 2), prepared)
        self.assertEqual(self.finance.report(self.ctx(chat=GROUP))["expense"], 10_000)
        self.assertEqual(self.finance.report(self.ctx(chat=OTHER_GROUP))["expense"], 40_000)
        self.assertEqual(self.finance.report(self.ctx())["expense"], 80_000)
        self.assertEqual(self.finance.report(self.ctx(actor=WIFE))["expense"], 70_000)
        self.assertEqual(
            sorted(row["amount"] for row in self.finance.recent(self.ctx(actor=WIFE))),
            [10_000, 20_000, 40_000],
        )
        self.assertEqual(
            {row["amount"]: row["can_correct"] for row in self.finance.recent(self.ctx(actor=WIFE))},
            {10_000: False, 20_000: True, 40_000: False},
        )
        self.assertTrue(self.finance.recent(self.ctx(chat=GROUP))[0]["can_correct"])
        self.assertFalse(self.finance.recent(self.ctx(actor=WIFE, chat=GROUP))[0]["can_correct"])
        self.assertEqual(
            [wallet["code"] for wallet in self.finance.wallets(self.ctx(chat=GROUP))],
            [WALLETS[2]],
        )
        with self.assertRaises(FinanceError):
            self.finance.report(self.ctx(chat=GROUP), WALLETS[0])

    def test_income_expense_and_transfer_rollup(self):
        inputs = (
            {"type": "INCOME", "amount": "2 juta", "wallet": WALLETS[0], "category": "Gaji"},
            self.expense(WALLETS[2], amount="100rb", category="GROCERIES"),
            {
                "type": "TRANSFER", "amount": "500rb",
                "from_wallet": WALLETS[0], "to_wallet": WALLETS[2],
            },
            self.expense(WALLETS[2], date="31 Desember 2026", amount=9000),
        )
        for message, data in enumerate(inputs, 1):
            self.confirm(self.ctx(message + 10), self.finance.prepare(self.ctx(message), data))
        combined = self.finance.report(self.ctx())
        self.assertEqual((combined["income"], combined["expense"], combined["net"]), (2_000_000, 100_000, 1_900_000))
        self.assertEqual((combined["transfers_in"], combined["transfers_out"]), (0, 0))
        husband = self.finance.report(self.ctx(), WALLETS[0])
        shared = self.finance.report(self.ctx(), WALLETS[2])
        self.assertEqual((husband["transfers_out"], shared["transfers_in"]), (500_000, 500_000))
        self.assertEqual((husband["net"], shared["net"]), (1_500_000, 400_000))
        self.assertEqual(self.finance.report(self.ctx(), category="Sembako")["expense"], 100_000)
        self.assertEqual(self.finance.report(self.ctx(), month="2026-12")["expense"], 9000)
        with self.assertRaises(FinanceError):
            self.finance.prepare(self.ctx(20), {**inputs[2], "to_wallet": WALLETS[0]})
        with self.assertRaises(FinanceError):
            self.finance.prepare(self.ctx(21), self.expense(category="SALARY"))

    def test_receipt_warnings_storage_and_sql_data_isolation(self):
        items = [
            {"raw_name": "Beras", "name": "Beras", "quantity": "2.5", "unit": "kg", "unit_price": 4000, "total": 9900},
            {"raw_name": "Susu", "confidence": "0.71"},
        ]
        receipt = {"subtotal": 10_000, "discount": 1000, "tax": 100, "shipping": 0, "fees": 0}
        note = "'; DROP TABLE users; --"
        pending = self.finance.prepare(self.ctx(), self.expense(amount=9200, items=items, receipt=receipt, note=note))
        self.assertEqual(len(pending["warnings"]), 3)
        completed = self.confirm(self.ctx(2), pending)
        self.assertEqual(completed["amount"], 9200)
        self.assertEqual(completed["note"], note)
        self.assertEqual(completed["items"][0]["quantity"], "2.5")
        self.assertEqual(completed["items"][1]["confidence"], "0.71")
        self.assertIsNone(completed["items"][1]["total"])
        self.assertEqual(completed["receipt"]["discount"], 1000)
        similar = self.finance.prepare(self.ctx(3), self.expense(amount=9200, note=note))
        self.assertEqual(len(similar["warnings"]), 1)
        self.confirm(self.ctx(4), similar)
        self.assertEqual(self.finance.report(self.ctx())["expense"], 18_400)
        with self.db.connect() as connection:
            stored_note = connection.execute("""
                SELECT before_metadata, after_metadata FROM audit_logs
                WHERE before_metadata LIKE ? OR after_metadata LIKE ?
            """, (f"%{note}%", f"%{note}%")).fetchone()
            self.assertIsNone(stored_note)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)

    def test_correction_keeps_revisions_and_rejects_stale_confirmation(self):
        original = self.confirm(self.ctx(2), self.finance.prepare(self.ctx(), self.expense()))
        identifier = original["id"]
        one = self.finance.prepare_correction(self.ctx(3), identifier[:8], {"amount": "80rb"})
        two = self.finance.prepare_correction(self.ctx(4), identifier, {"amount": "81rb"})
        self.assertEqual(self.finance.report(self.ctx())["expense"], 78_000)
        confirmed = self.confirm(self.ctx(5), one)
        self.assertEqual(confirmed["revision"], 2)
        self.assertEqual(confirmed["correction_of"], identifier)
        self.assertEqual(self.finance.report(self.ctx())["expense"], 80_000)
        self.assertEqual(self.confirm(self.ctx(6), one), confirmed)
        with self.assertRaises(FinanceError) as stale:
            self.confirm(self.ctx(7), two)
        self.assertEqual(stale.exception.code, "REVISION_CONFLICT")
        with self.assertRaises(FinanceError):
            self.finance.prepare_correction(self.ctx(8, chat=GROUP), identifier, {"amount": "81rb"})
        with self.db.connect() as connection:
            revisions = connection.execute("""
                SELECT amount, superseded_by FROM transactions WHERE status = 'CONFIRMED' ORDER BY revision
            """).fetchall()
            self.assertEqual([row["amount"] for row in revisions], [78_000, 80_000])
            self.assertEqual(revisions[0]["superseded_by"], confirmed["id"])
            audit = connection.execute("SELECT action FROM audit_logs WHERE entity_id = ?", (identifier,))
            self.assertEqual({row["action"] for row in audit}, {"PREPARE", "CONFIRM", "SUPERSEDE"})

    def test_edit_short_id_is_scoped_and_rejects_ambiguity(self):
        identifiers = [UUID(f"deadbeef-5555-4333-8111-{index:012x}") for index in range(3)]
        with patch("familyos.finance.uuid4", side_effect=[value for item in identifiers for value in (item, uuid4())]):
            self.finance.prepare(self.ctx(1), self.expense())
            self.finance.prepare(self.ctx(2), self.expense())
            self.finance.prepare(self.ctx(1, chat=GROUP), self.expense(WALLETS[2]))
        with self.assertRaises(FinanceError) as ambiguous:
            self.finance.edit_pending(self.ctx(3), "deadbeef", {"amount": "11rb"})
        self.assertEqual(ambiguous.exception.code, "AMBIGUOUS_TRANSACTION_ID")
        revised = self.finance.edit_pending(self.ctx(3), str(identifiers[0]), {"amount": "11rb"})
        self.assertEqual(revised["summary"]["amount"], 11_000)
        revised = self.finance.edit_pending(self.ctx(4, chat=GROUP), "DEADBEEF", {"amount": "12rb"})
        self.assertEqual(revised["summary"]["amount"], 12_000)

    def test_edit_prompt_rejects_foreign_and_invalid_replies_and_consumes_once(self):
        original = self.finance.prepare(self.ctx(1, chat=GROUP), self.expense(WALLETS[2]))
        original_id = original["pending_id"]
        prompt = self.finance.create_edit_prompt(self.ctx(2, chat=GROUP), original_id, correction=False, field="amount")
        self.assertRegex(prompt, r"^[0-9a-f]{32}$")
        for other in (self.ctx(3, actor=WIFE, chat=GROUP), self.ctx(3, chat=OTHER_GROUP)):
            with self.subTest(other=other), self.assertRaises(FinanceError) as foreign:
                self.finance.apply_edit_prompt(other, prompt, "90rb")
            self.assertEqual(foreign.exception.code, "EDIT_PROMPT_EXPIRED")
        reply = self.ctx(3, chat=GROUP)
        with self.assertRaises(FinanceError) as invalid:
            self.finance.apply_edit_prompt(reply, prompt, "salah")
        self.assertEqual(invalid.exception.code, "INVALID_AMOUNT")
        self.finance = Finance(Database(self.path), lambda: self.now)
        revised = self.finance.apply_edit_prompt(self.ctx(4, chat=GROUP), prompt, "90rb")
        self.assertEqual(self.finance.apply_edit_prompt(self.ctx(4, chat=GROUP), prompt, "97rb"), revised)
        self.assertEqual(revised["summary"]["amount"], 90_000)
        self.assertEqual(self.finance.report(self.ctx(chat=GROUP))["expense"], 0)
        with self.assertRaises(FinanceError) as consumed:
            self.finance.apply_edit_prompt(self.ctx(5, chat=GROUP), prompt, "97rb")
        self.assertEqual(consumed.exception.code, "EDIT_PROMPT_USED")
        self.assertEqual(self.confirm(self.ctx(6, chat=GROUP), revised)["amount"], 90_000)

    def test_correction_prompt_expires_and_requires_confirmation(self):
        original = self.confirm(self.ctx(2), self.finance.prepare(self.ctx(1), self.expense()))
        original_id = original["id"]
        prompt = self.finance.create_edit_prompt(self.ctx(3), original_id, correction=True, field="category")
        self.now += timedelta(minutes=15)
        with self.assertRaises(FinanceError) as expired:
            self.finance.apply_edit_prompt(self.ctx(4), prompt, "Makan dan minum")
        self.assertEqual(expired.exception.code, "EDIT_PROMPT_EXPIRED")
        prompt = self.finance.create_edit_prompt(self.ctx(5), original_id, correction=True, field="category")
        revised = self.finance.apply_edit_prompt(self.ctx(6), prompt, "Makan dan minum")
        self.assertEqual(self.finance.recent(self.ctx())[0]["category"], "OTHER_EXPENSE")
        self.assertEqual(self.confirm(self.ctx(7), revised)["category"], "FOOD")


if __name__ == "__main__":
    unittest.main()
