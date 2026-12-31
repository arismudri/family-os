import base64
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock, patch

from familyos.__main__ import seed
from familyos.db import Database
from familyos.finance import Finance
from familyos.providers import JSONProvider, ProviderError
from familyos.receipts import extract_receipt
from familyos.telegram import Telegram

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

    def test_receipt_missing_currency_direction_date_total_and_precision(self):
        provider = Mock()
        for key, value in (("currency", None), ("type", None), ("date", None), ("amount", None),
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
        reply = self.respond(request)["user_message"]
        self.assertIn("Total struk berbeda", reply)
        command = reply.splitlines()[-1]
        identifier = command.split()[1]
        replacement = self.respond(event(2, text=f'/edit {identifier} {{"amount":78000}}'))
        self.assertTrue(replacement["ok"], replacement)
        self.assertNotIn("Total struk berbeda", replacement["user_message"])
        self.assertFalse(self.respond(event(3, text=command))["ok"])
        final = self.respond(event(4, text=replacement["user_message"].splitlines()[-1]))
        self.assertIn("Transaksi tercatat", final["user_message"])
        self.text.extract.assert_not_called()
        with self.db.connect() as connection:
            self.assertEqual(connection.execute(
                "SELECT status, amount FROM transactions ORDER BY rowid DESC LIMIT 1"
            ).fetchone()[:], ("CONFIRMED", 78000))

    def test_unavailable_vision_does_not_route_photo_to_text(self):
        self.telegram.vision_provider = None
        self.assertEqual(self.respond(event(photo=True))["error_code"], "VISION_NOT_CONFIGURED")
        self.text.extract.assert_not_called()
        self.assertIn("/konfirmasi", self.respond(event(2, text="beras"))["user_message"])
        self.telegram.vision_provider = self.vision
        self.vision.extract.side_effect = ProviderError("PROVIDER_UNAVAILABLE")
        self.assertEqual(self.respond(event(3, photo=True, image=base64.b64encode(PNG).decode()))["error_code"],
                         "PROVIDER_UNAVAILABLE")
        self.text.extract.assert_called_once()

    def test_vision_http_failure_shows_status_without_provider_details(self):
        self.telegram.vision_provider = JSONProvider("https://test.invalid/v1", "mock", "test-key")
        image = base64.b64encode(PNG).decode()
        for status in (400, 429, 503):
            error = HTTPError("https://test.invalid/v1/chat/completions", status, "private detail", {}, None)
            with self.subTest(status=status), patch("familyos.providers.build_opener") as opener:
                opener.return_value.open.side_effect = error
                reply = self.respond(event(photo=True, image=image))
                self.assertFalse(reply["ok"])
                self.assertIn(f"HTTP {status}", reply["user_message"])
                self.assertNotIn("private detail", reply["user_message"])
                self.assertNotIn("test-key", reply["user_message"])
        self.text.extract.assert_not_called()
        with self.db.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)

    def test_expired_confirmation_and_duplicate_do_not_requery_model(self):
        request = event(text="beras")
        command = self.respond(request)["user_message"].splitlines()[-1]
        self.assertEqual(self.respond(request)["user_message"].splitlines()[-1], command)
        self.finance.clock = lambda: datetime(2026, 12, 31, tzinfo=UTC)
        self.assertEqual(self.respond(event(2, text=command))["error_code"], "TOKEN_EXPIRED")
        self.assertEqual(self.respond(request)["error_code"], "SOURCE_ALREADY_PROCESSED")
        self.text.extract.assert_called_once()


if __name__ == "__main__":
    unittest.main()
