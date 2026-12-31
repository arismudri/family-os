import base64
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import Mock, patch

from familyos.__main__ import seed
from familyos.db import Database
from familyos.finance import Finance
from familyos.providers import JSONProvider, ProviderError
from familyos.receipts import extract_receipt
from familyos.telegram import Telegram, expand_uuid

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII=")
DATA = {"type": "EXPENSE", "wallet": "HOUSEHOLD_SHARED", "category": "FOOD", "amount": 78000}
RECEIPT = DATA | {
    "currency": "IDR", "merchant": "Toko uji", "date": "2026-12-30",
    "subtotal": 80000, "discount": 3000, "tax": 1000, "shipping": 0, "fees": 0,
    "items": [{"raw_name": "Beras", "quantity": "2", "unit": "kg", "unit_price": 40000, "total": 80000}],
}


def event(message=1, actor=111, chat=None, **data):
    return {"message_id": message, "actor_id": actor, "chat_id": actor if chat is None else chat,
            "chat_type": "group" if chat and chat < 0 else "private", **data}


class SetupTests(unittest.TestCase):
    def test_single_user_setup_and_later_two_user_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.sqlite3")
            with patch.dict(os.environ, {"FAMILYOS_TELEGRAM_USERS": "111", "FAMILYOS_TELEGRAM_GROUPS": ""}):
                with self.assertRaises(ValueError):
                    seed(db)
                seed(db, single_user=True)
            handler = Telegram(Finance(db))
            pending = handler.respond(event(
                text='/catat {"type":"EXPENSE","wallet":"HOUSEHOLD_SHARED","amount":"78rb"}',
            ))
            self.assertTrue(pending["ok"], pending)
            command = pending["user_message"].splitlines()[-1]
            self.assertTrue(handler.respond(event(2, text=command))["ok"])
            self.assertEqual(handler.respond(event(actor=222, text="/dompet"))["error_code"], "FORBIDDEN")
            with db.connect() as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0], 2)
            with patch.dict(os.environ, {"FAMILYOS_TELEGRAM_USERS": "111,222", "FAMILYOS_TELEGRAM_GROUPS": ""}):
                seed(db)
            self.assertTrue(handler.respond(event(actor=222, text="/dompet"))["ok"])
            with patch.dict(os.environ, {"FAMILYOS_TELEGRAM_USERS": "111", "FAMILYOS_TELEGRAM_GROUPS": ""}):
                with self.assertRaises(ValueError):
                    seed(db, single_user=True)


class ProviderTests(unittest.TestCase):
    def test_chat_and_responses_send_bytes_to_vision_only(self):
        for protocol in ("chat", "responses"):
            with self.subTest(protocol=protocol):
                raw = json.dumps(RECEIPT)
                fake = Mock(return_value={
                    "choices": [{"message": {"content": raw}}],
                    "output": [{"type": "message", "content": [{"type": "output_text", "text": raw}]}],
                    "usage": {"input_tokens": 12, "output_tokens": 4, "prompt_tokens": 12, "completion_tokens": 4},
                })
                provider = JSONProvider("https://test.invalid/v1", "mock", "fake", protocol, fake)
                provider.observe = Mock()
                data = extract_receipt(provider, "struk uji", PNG)
                self.assertEqual(data["items"][0]["quantity"], "2")
                self.assertEqual(data["amount"], 78000)
                self.assertIn(base64.b64encode(PNG).decode(), json.dumps(fake.call_args.args[2]))
                self.assertNotIn("tools", fake.call_args.args[2])
                provider.observe.assert_called_once_with("test.invalid", "mock", 12, 4)

    def test_malformed_response_and_unsupported_image(self):
        transport = Mock(return_value={"choices": [{"message": {"content": '[1]'}}]})
        provider = JSONProvider("https://test.invalid", "mock", "fake", transport=transport)
        with self.assertRaisesRegex(ProviderError, "INVALID_IMAGE"):
            extract_receipt(provider, "", b"bad bytes")
        transport.assert_not_called()
        with self.assertRaisesRegex(ProviderError, "INVALID_EXTRACTION"):
            extract_receipt(provider, "", PNG)

    def test_image_timeout_is_longer_and_reported_separately(self):
        provider = JSONProvider("https://test.invalid/v1", "mock", "fake")
        for image, expected_timeout in ((None, 12), (PNG, 28)):
            for failure in (TimeoutError(), URLError(TimeoutError())):
                with self.subTest(image=bool(image), failure=type(failure)), patch(
                    "familyos.providers.build_opener"
                ) as opener:
                    opener.return_value.open.side_effect = failure
                    with self.assertRaisesRegex(ProviderError, "PROVIDER_TIMEOUT"):
                        provider.extract("instruksi uji", "keterangan uji", image)
                    opener.return_value.open.assert_called_once()
                    self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], expected_timeout)

    def test_invalid_http_response_is_distinct_from_connection_failure(self):
        provider = JSONProvider("https://test.invalid/v1", "mock", "fake")
        with patch("familyos.providers.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b"not JSON"
            with self.assertRaisesRegex(ProviderError, "PROVIDER_INVALID_RESPONSE"):
                provider.extract("instruksi uji", "keterangan uji", PNG)
            opener.return_value.open.side_effect = URLError(OSError("private upstream detail"))
            with self.assertRaisesRegex(ProviderError, "^PROVIDER_UNAVAILABLE$"):
                provider.extract("instruksi uji", "keterangan uji", PNG)

    def test_reasoning_effort_and_truncated_output_for_both_protocols(self):
        for protocol, reasoning, response in (
            ("chat", {"reasoning_effort": "minimal"},
             {"choices": [{"finish_reason": "length", "message": {"content": None}}]}),
            ("responses", {"reasoning": {"effort": "minimal"}},
             {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": []}),
        ):
            with self.subTest(protocol=protocol):
                transport = Mock(return_value=response)
                provider = JSONProvider("https://test.invalid/v1", "mock", "fake", protocol, transport,
                                        reasoning_effort="minimal")
                provider.observe = Mock()
                with self.assertRaisesRegex(ProviderError, "PROVIDER_OUTPUT_TRUNCATED"):
                    provider.extract("instruksi uji", "keterangan uji", PNG)
                transport.assert_called_once()
                self.assertEqual(transport.call_args.args[2] | reasoning, transport.call_args.args[2])
                provider.observe.assert_called_once()

    def test_receipt_foreign_currency_missing_fields_and_precision(self):
        provider = Mock()
        for key, value in (("currency", "USD"), ("type", None), ("date", None), ("amount", None),
                           ("amount", 78000.5), ("items", [{"name": "Beras", "quantity": "1e-198"}])):
            with self.subTest(key=key, value=value), self.assertRaises(ProviderError):
                provider.extract.return_value = RECEIPT | {key: value}
                extract_receipt(provider, "", PNG)


class TelegramTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "test.sqlite3"
        self.db = Database(path)
        self.db.initialize()
        self.db.seed([(111, "Suami"), (222, "Istri")], [-100123])
        self.finance = Finance(self.db, lambda: datetime(2026, 12, 30, tzinfo=UTC))
        self.text = Mock()
        self.text.extract.return_value = {"intent": "prepare", "data": DATA}
        self.vision = Mock()
        self.vision.extract.return_value = RECEIPT
        self.telegram = Telegram(self.finance, self.text, self.vision)

    def respond(self, request):
        result = self.telegram.respond(request)
        self.assertTrue(result["correlation_id"])
        return result

    def test_wallet_command_formats_visible_wallets_and_access(self):
        chat = -100123
        with self.db.connect(write=True) as connection:
            connection.execute("""
                UPDATE wallet_permissions SET can_record = 0
                WHERE wallet_id = (SELECT id FROM wallets WHERE code = 'HOUSEHOLD_SHARED')
            """)
        result = self.respond(event(chat=chat, text="/dompet"))
        self.assertEqual(result["user_message"], "👛 Dompet di chat ini\n\n"
                         "• Kas bersama (hanya lihat)\n\n"
                         "Contoh lihat laporan: /bulanini Kas bersama")
        report = self.respond(event(2, chat=chat, text="/bulanini Kas bersama"))
        self.assertTrue(report["ok"], report)
        private = self.respond(event(3, text="/dompet"))
        self.assertIn("• Dompet suami\n", private["user_message"])

    def test_category_command_groups_display_labels_by_kind(self):
        result = self.respond(event(text="/kategori"))
        expense, income = result["user_message"].split("\n\nPemasukan\n")
        self.assertIn("\n\nPengeluaran\n", expense)
        self.assertIn("\n• Makan dan minum", expense)
        self.assertEqual(income.splitlines(), ["• Pemasukan lainnya", "• Gaji"])

    def test_edit_and_correct_through_prompt_and_history_buttons(self):
        chat = -100123
        prepared = self.respond(event(1, chat=chat, text="jajan keluarga 15k"))
        confirm, cancel, edit = prepared["data"]["inline_keyboard"][0]
        self.assertEqual([button["text"] for button in (confirm, cancel, edit)], ["Konfirmasi", "Batal", "Edit"])
        menu = self.respond(event(2, chat=chat, callback_data=edit["callback_data"]))
        amount, category, note = menu["data"]["inline_keyboard"][0]
        self.assertEqual([button["text"] for button in (amount, category, note)], ["Nominal", "Kategori", "Catatan"])
        prompt = self.respond(event(3, chat=chat, callback_data=amount["callback_data"]))
        self.assertTrue(prompt["data"]["force_reply"])
        reference = prompt["data"]["edit_reference"]
        self.assertNotIn(reference, prompt["user_message"])
        self.assertTrue(self.respond(event(100, chat=chat, bind_edit_prompt=reference))["ok"])
        reply = {"text": "18rb", "reply_to_bot_text": prompt["user_message"], "reply_to_bot_message_id": 100}
        self.assertFalse(self.respond(event(4, actor=222, chat=chat, **reply))["ok"])
        self.assertFalse(self.respond(event(4, **reply))["ok"])
        invalid = self.respond(event(4, chat=chat, **(reply | {"text": "salah"})))
        self.assertEqual(invalid["error_code"], "INVALID_AMOUNT")
        edited = self.respond(event(5, chat=chat, **reply))
        self.assertIn("Rp18.000", edited["user_message"])
        self.assertEqual(self.respond(event(5, chat=chat, **reply))["data"], edited["data"])
        self.assertFalse(self.respond(event(6, chat=chat, **reply))["ok"])
        self.assertFalse(self.respond(event(7, chat=chat, callback_data=confirm["callback_data"]))["ok"])
        final = self.respond(event(8, chat=chat, callback_data=edited["data"]["callback_data"]))
        self.assertIn("Transaksi tercatat", final["user_message"])

        visible = self.respond(event(9, actor=222, chat=chat, text="/terakhir"))
        self.assertIn("Rp18.000", visible["user_message"])
        self.assertNotIn("inline_keyboard", visible["data"])
        recent = self.respond(event(9, chat=chat, text="/terakhir"))
        [[correct]] = recent["data"]["inline_keyboard"]
        self.assertEqual(correct["text"], "Koreksi transaksi 1")
        self.assertNotIn(expand_uuid(correct["callback_data"].split(":")[1]), recent["user_message"])
        correction = self.respond(event(10, chat=chat, callback_data=correct["callback_data"]))
        field = next(button for button in correction["data"]["inline_keyboard"][0] if button["text"] == "Kategori")
        prompt = self.respond(event(11, chat=chat, callback_data=field["callback_data"]))
        self.assertTrue(self.respond(event(101, chat=chat, bind_edit_prompt=prompt["data"]["edit_reference"]))["ok"])
        revised = self.respond(event(12, chat=chat, reply_to_bot_text=prompt["user_message"],
                                     reply_to_bot_message_id=101, text="Transportasi"))
        self.assertIn("Kategori: Transportasi", revised["user_message"])
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT category_code FROM transactions WHERE status='CONFIRMED'")
                             .fetchone()[0], "FOOD")
        final = self.respond(event(13, chat=chat, callback_data=revised["data"]["callback_data"]))
        self.assertIn("Kategori: Transportasi", final["user_message"])
        self.text.extract.assert_not_called()
        self.vision.extract.assert_not_called()

    def test_report_and_transaction_show_labels_instead_of_payloads(self):
        self.text.extract.return_value = {
            "intent": "report", "wallet_scope": "HOUSEHOLD_SHARED", "category": "FOOD",
        }
        report = self.respond(event(text="laporan makan"))
        self.assertIn("Dompet: Kas bersama", report["user_message"])
        self.assertIn("Kategori: Makan dan minum", report["user_message"])
        self.assertIn("1 Desember 2026", report["user_message"])
        self.assertNotIn("HOUSEHOLD_SHARED", report["user_message"])
        self.assertNotIn("FOOD", report["user_message"])

        self.text.extract.return_value = {"intent": "prepare", "data": DATA | {"note": '{"data": [42]}'}}
        pending = self.respond(event(2, text="beras"))
        self.assertIn("Catatan: Isi terstruktur disembunyikan", pending["user_message"])
        self.assertNotIn('{"data":', pending["user_message"])

    def test_cancel_command_takes_precedence_when_replying_to_edit_prompt(self):
        prepared = self.respond(event(text="jajan keluarga 15k"))
        edit = prepared["data"]["inline_keyboard"][0][2]
        menu = self.respond(event(2, callback_data=edit["callback_data"]))
        note = menu["data"]["inline_keyboard"][0][2]
        prompt = self.respond(event(3, callback_data=note["callback_data"]))
        pending_id = expand_uuid(prepared["data"]["cancel_callback_data"].split(":")[1])
        reply = self.respond(event(4, text=f"/batal {pending_id}", reply_to_bot_text=prompt["user_message"]))
        self.assertIn("dibatalkan", reply["user_message"])
        with self.db.connect() as connection:
            self.assertEqual([row[0] for row in connection.execute("SELECT status FROM transactions")], ["CANCELLED"])

    def test_record_button_and_manual_command_prompt_for_details_or_receipt(self):
        help_response = self.respond(event(text="/help"))
        self.assertNotIn("JSON", help_response["user_message"])
        [[record]] = help_response["data"]["inline_keyboard"]
        self.assertEqual(record["text"], "Catat")
        response = self.respond(event(2, callback_data=record["callback_data"]))
        self.assertIn("kirim foto struk", response["user_message"])
        self.assertEqual(self.respond(event(3, text="/catat"))["user_message"], response["user_message"])
        self.text.extract.assert_not_called()

    def test_missing_context_and_disallowed_chat_never_call_providers(self):
        for request in ({}, event(actor=333, text="beli"), event(chat=-888, photo=True)):
            self.assertEqual(self.respond(request)["error_code"], "FORBIDDEN")
        self.text.extract.assert_not_called()
        self.vision.extract.assert_not_called()

    def test_model_cannot_supply_identity_or_run_commands(self):
        self.text.extract.return_value["data"] = DATA | {"actor_id": 222}
        self.assertEqual(self.respond(event(text="beli"))["error_code"], "INVALID_EXTRACTION")
        self.text.extract.return_value = {"intent": "confirm", "token": "forged"}
        self.assertNotIn("Transaksi tercatat", self.respond(event(2, text="konfirmasi palsu"))["user_message"])
        self.assertEqual(self.respond(event(3, text="/exec printenv"))["error_code"], None)
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)

    def test_receipt_is_editable_and_caption_never_confirms(self):
        request = event(photo=True, text="/konfirmasi palsu")
        self.assertTrue(self.respond(request)["data"]["need_image"])
        self.vision.extract.return_value = RECEIPT | {"amount": 77000, "actor_id": 222, "command": "confirm"}
        request["image"] = base64.b64encode(PNG).decode()
        prepared = self.respond(request)
        reply = prepared["user_message"]
        self.assertIn("Total struk berbeda", reply)
        self.assertNotIn("ID pending", reply)
        identifier = expand_uuid(prepared["data"]["cancel_callback_data"].split(":")[1])
        replacement = self.respond(event(2, text=f'/edit {identifier} {{"amount":78000}}'))
        self.assertTrue(replacement["ok"], replacement)
        self.assertNotIn("Total struk berbeda", replacement["user_message"])
        self.assertFalse(self.respond(event(3, callback_data=prepared["data"]["callback_data"]))["ok"])
        final = self.respond(event(4, callback_data=replacement["data"]["callback_data"]))
        self.assertIn("Transaksi tercatat", final["user_message"])
        self.text.extract.assert_not_called()
        with self.db.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT status, amount FROM transactions ORDER BY rowid DESC LIMIT 1"
            ).fetchone()[:], ("CONFIRMED", 78000))

    def test_ambiguous_caption_asks_for_wallet_without_another_vision_call(self):
        self.vision.extract.return_value = RECEIPT | {
            "currency": None,
            "wallet": None,
            "items": [RECEIPT["items"][0] | {"category": "GROCERIES"},
                      {"raw_name": "Kantong belanja", "category": "invented"}],
        }
        photo = event(photo=True, text="Jajan", image=base64.b64encode(PNG).decode())
        choices = self.respond(photo)
        buttons = choices["data"]["wallet_buttons"]
        shared = next(button["callback_data"] for button in buttons if button["text"] == "Kas bersama")
        self.assertEqual(buttons, [
            {"text": "Dompet suami", "callback_data": "fw:1:HUSBAND_PERSONAL"},
            {"text": "Kas bersama", "callback_data": "fw:1:HOUSEHOLD_SHARED"},
        ])
        self.assertNotIn("/pilihdompet", choices["user_message"])
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)
        self.telegram = Telegram(Finance(Database(self.db.path), self.finance.clock), self.text)
        self.assertEqual(self.respond(event(photo=True))["data"]["wallet_buttons"], buttons)
        self.assertEqual(self.respond(event(2, actor=222, callback_data=shared))["error_code"],
                         "RECEIPT_DRAFT_NOT_FOUND")
        self.assertEqual(self.respond(event(2, chat=-100123, callback_data=shared))["error_code"],
                         "RECEIPT_DRAFT_NOT_FOUND")
        self.assertEqual(self.respond(event(2, callback_data="fw:1:WIFE_PERSONAL"))["error_code"],
                         "WALLET_UNAVAILABLE")
        prepared = self.respond(event(3, callback_data=shared))
        pending = prepared["user_message"]
        self.assertIn("Kas bersama", pending)
        self.assertIn("Kategori: Makan dan minum", pending)
        self.assertIn("Sembako", pending)
        self.assertIn("Pengeluaran lainnya", pending)
        self.assertEqual(self.respond(event(4, callback_data=shared))["user_message"], pending)
        with self.db.connect() as connection:
            self.assertEqual([row[0] for row in connection.execute("SELECT status FROM transactions")], ["PENDING"])
        final = self.respond(event(5, callback_data=prepared["data"]["callback_data"]))
        self.assertIn("Transaksi tercatat", final["user_message"])
        self.assertIn("Rp78.000", self.respond(event(6, text="/terakhir HOUSEHOLD_SHARED"))["user_message"])
        self.vision.extract.assert_called_once()
        self.text.extract.assert_not_called()
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT status, currency FROM transactions").fetchone()[:],
                             ("CONFIRMED", "IDR"))
            categories = connection.execute("SELECT category_code FROM transaction_items ORDER BY position")
            self.assertEqual([row[0] for row in categories], ["GROCERIES", "OTHER_EXPENSE"])
            self.assertIsNone(connection.execute("SELECT payload FROM receipt_wallet_drafts").fetchone()[0])

    def test_short_captions_select_wallet_with_or_without_catat(self):
        self.vision.extract.return_value = RECEIPT | {"type": None}
        image = base64.b64encode(PNG).decode()
        for number, (caption, expected, actor, wallet) in enumerate((
            ("/catat jajan suami", "jajan suami", 111, "Dompet suami"),
            ("/catat jajan istri", "jajan istri", 222, "Dompet istri"),
            ("/catat belanja istri", "belanja istri", 222, "Dompet istri"),
            ("belanja keluarga", "belanja keluarga", 222, "Kas bersama"),
            ("Beli keluarga", "Beli keluarga", 111, "Kas bersama"),
        ), 1):
            with self.subTest(caption=caption):
                no_photo = self.respond(event(number, actor=actor, text=caption))
                self.assertIn("Kirim foto struk", no_photo["user_message"])
                photo = self.respond(event(number, actor=actor, text=caption, photo=True, image=image))
                self.assertTrue(photo["ok"], photo)
                self.assertIn(f"Pengeluaran · {wallet} · Rp78.000", photo["user_message"])
                self.assertIn("callback_data", photo["data"])
                self.assertNotIn("/pilihdompet", photo["user_message"])
                self.assertEqual(self.vision.extract.call_args.args[1], expected)
        self.text.extract.assert_not_called()

    def test_unavailable_receipt_wallet_offers_only_permitted_choices(self):
        image = base64.b64encode(PNG).decode()
        for number, caption, actor, chat, codes in (
            (10, "jajan istri", 111, 111, ["HUSBAND_PERSONAL", "HOUSEHOLD_SHARED"]),
            (11, "/catat jajan istri", 111, 111, ["HUSBAND_PERSONAL", "HOUSEHOLD_SHARED"]),
            (12, "jajan istri", 222, -100123, ["HOUSEHOLD_SHARED"]),
        ):
            with self.subTest(caption=caption, chat=chat):
                photo = event(number, actor, chat, text=caption, photo=True, image=image)
                reply = self.respond(photo)
                self.assertTrue(reply["ok"], reply)
                self.assertNotIn("callback_data", reply["data"])
                self.assertIn("Dompet tersebut tidak tersedia", reply["user_message"])
                self.assertNotIn("/pilihdompet", reply["user_message"])
                buttons = reply["data"]["wallet_buttons"]
                self.assertEqual([button["callback_data"] for button in buttons],
                                 [f"fw:{number}:{code}" for code in codes])
                self.assertTrue(all(len(button["callback_data"].encode()) <= 64 for button in buttons))
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)
        self.assertEqual(self.respond(event(13, text="/pilihdompet 10 WIFE_PERSONAL"))["error_code"],
                         "WALLET_UNAVAILABLE")
        pending = self.respond(event(14, text="/pilihdompet 10 HOUSEHOLD_SHARED"))
        self.assertIn("Kas bersama · Rp78.000", pending["user_message"])
        self.assertIn("callback_data", pending["data"])
        self.assertEqual(self.vision.extract.call_count, 3)

    def test_wallet_button_rejects_malformed_and_expired_selection(self):
        self.respond(event(photo=True, text="jajan istri", image=base64.b64encode(PNG).decode()))
        for data in ("fw:1", "fw:9999999999999999999:HOUSEHOLD_SHARED", "fw:0:HOUSEHOLD_SHARED"):
            self.assertEqual(self.respond(event(2, callback_data=data))["error_code"], "INVALID_WALLET_CHOICE")
        self.finance.clock = lambda: datetime(2026, 12, 30, 0, 16, tzinfo=UTC)
        expired = self.respond(event(3, callback_data="fw:1:HOUSEHOLD_SHARED"))
        self.assertEqual(expired["error_code"], "RECEIPT_DRAFT_EXPIRED")
        self.vision.extract.assert_called_once()

    def test_short_expense_text_with_amount_prepares_without_ai(self):
        response = self.respond(event(text="/catat beli keluarga Rp12.000"))
        self.assertIn("Pengeluaran · Kas bersama · Rp12.000", response["user_message"])
        self.assertIn("callback_data", response["data"])
        self.text.extract.assert_not_called()

    def test_text_expense_with_unavailable_wallet_can_choose_and_confirm(self):
        self.text.extract.return_value = {"intent": "prepare", "data": DATA | {
            "wallet": "WIFE_PERSONAL", "amount": "15k", "note": "mie gacoan",
        }}
        request = event(text="jajan istri mie gacoan 15k")
        reply = self.respond(request)
        self.assertTrue(reply["ok"], reply)
        buttons = reply["data"]["wallet_buttons"]
        self.assertEqual([button["text"] for button in buttons], ["Dompet suami", "Kas bersama"])
        self.assertNotIn("Struk", reply["user_message"])
        self.assertEqual(self.respond(request)["data"]["wallet_buttons"], buttons)
        picked = self.respond(event(2, callback_data=buttons[1]["callback_data"]))
        self.assertIn("Kas bersama · Rp15.000", picked["user_message"])
        self.assertIn("Catatan: mie gacoan", picked["user_message"])
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT status, source FROM transactions").fetchone()[:],
                             ("PENDING", "TEXT"))
        final = self.respond(event(3, callback_data=picked["data"]["callback_data"]))
        self.assertIn("Transaksi tercatat", final["user_message"])
        self.text.extract.assert_called_once()
        self.vision.extract.assert_not_called()
        self.vision.extract.assert_not_called()

    def test_manual_expense_with_owner_first_and_item_prepares_without_ai(self):
        response = self.respond(event(text="/catat suami jajan teh botol sosro 4000"))
        self.assertIn("Pengeluaran · Dompet suami · Rp4.000", response["user_message"])
        self.assertIn("Kategori: Makan dan minum", response["user_message"])
        self.assertIn("Catatan: teh botol sosro", response["user_message"])
        self.assertIn("callback_data", response["data"])
        self.text.extract.assert_not_called()
        self.vision.extract.assert_not_called()

    def test_unavailable_vision_does_not_route_photo_to_text(self):
        self.telegram.vision_provider = None
        self.assertEqual(self.respond(event(photo=True))["error_code"], "VISION_NOT_CONFIGURED")
        self.text.extract.assert_not_called()
        self.assertIn("callback_data", self.respond(event(2, text="beras"))["data"])
        self.telegram.vision_provider = self.vision
        self.vision.extract.side_effect = ProviderError("PROVIDER_UNAVAILABLE")
        self.assertEqual(self.respond(event(3, photo=True, image=base64.b64encode(PNG).decode()))["error_code"],
                         "PROVIDER_UNAVAILABLE")
        self.text.extract.assert_called_once()

    def test_confirmation_button_rejects_invalid_and_expired_callbacks_without_ai(self):
        prepared = self.respond(event(text="beli keluarga 12rb"))
        button = prepared["data"]["callback_data"]
        self.assertLessEqual(len(button.encode("ascii")), 64)
        self.assertNotIn(button.rsplit(":", 1)[-1], prepared["user_message"])
        self.assertNotIn("/konfirmasi", prepared["user_message"])
        for invalid in ("fc:malformed", button[:-1] + ("A" if button[-1] != "A" else "B")):
            reply = self.respond(event(2, callback_data=invalid, text="beli keluarga 12rb"))
            self.assertEqual(reply["error_code"], "INVALID_TOKEN")
        self.finance.clock = lambda: datetime(2026, 12, 31, tzinfo=UTC)
        expired = self.respond(event(2, callback_data=button))
        self.assertEqual(expired["error_code"], "TOKEN_EXPIRED")
        self.text.extract.assert_not_called()
        self.vision.extract.assert_not_called()
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT status FROM transactions").fetchone()[0], "PENDING")

    def test_cancel_button_and_command_cancel_only_owned_pending_transactions(self):
        prepared = self.respond(event(text="jajan keluarga 15k"))
        cancel = prepared["data"]["cancel_callback_data"]
        confirm = prepared["data"]["callback_data"]
        self.assertLessEqual(len(cancel.encode()), 64)
        for request in (event(2, actor=222, callback_data=cancel), event(2, chat=-100123, callback_data=cancel)):
            self.assertEqual(self.respond(request)["error_code"], "TRANSACTION_NOT_FOUND")
        self.assertEqual(self.respond(event(2, callback_data="fb:invalid"))["error_code"], "INVALID_CANCEL")
        self.assertIn("dibatalkan", self.respond(event(3, callback_data=cancel))["user_message"])
        self.assertTrue(self.respond(event(4, callback_data=cancel))["ok"])
        self.assertEqual(self.respond(event(5, callback_data=confirm))["error_code"], "NOT_PENDING")

        prepared = self.respond(event(6, text="belanja keluarga 17k"))
        pending_id = expand_uuid(prepared["data"]["cancel_callback_data"].split(":")[1])
        self.assertTrue(self.respond(event(7, text=f"/batal {pending_id}"))["ok"])
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT status, COUNT(*) FROM transactions GROUP BY status")
                             .fetchone()[:], ("CANCELLED", 2))
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'CANCEL'")
                             .fetchone()[0], 2)
        self.text.extract.assert_not_called()
        self.vision.extract.assert_not_called()

    def test_vision_http_failure_uses_friendly_message(self):
        self.telegram.vision_provider = JSONProvider("https://test.invalid/v1", "mock", "test-key")
        image = base64.b64encode(PNG).decode()
        for status in (400, 429, 503):
            error = HTTPError("https://test.invalid/v1/chat/completions", status, "private detail", {}, None)
            with self.subTest(status=status), patch("familyos.providers.build_opener") as opener:
                opener.return_value.open.side_effect = error
                reply = self.respond(event(photo=True, image=image))
                self.assertFalse(reply["ok"])
                self.assertNotIn(f"HTTP {status}", reply["user_message"])
                self.assertIn("coba", reply["user_message"].casefold())
                self.assertNotIn("private detail", reply["user_message"])
                self.assertNotIn("test-key", reply["user_message"])
        self.text.extract.assert_not_called()
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)

    def test_replayed_prepare_and_legacy_confirmation_do_not_requery_model(self):
        request = event(text="beras")
        prepared = self.respond(request)
        button = prepared["data"]["callback_data"]
        self.assertEqual(self.respond(request)["data"]["callback_data"], button)
        identifier = expand_uuid(prepared["data"]["cancel_callback_data"].split(":")[1])
        token = button.rsplit(":", 1)[-1]
        self.assertTrue(self.respond(event(2, text=f"/konfirmasi {identifier} {token}"))["ok"])
        self.assertEqual(self.respond(request)["error_code"], "SOURCE_ALREADY_PROCESSED")
        self.text.extract.assert_called_once()


if __name__ == "__main__":
    unittest.main()
