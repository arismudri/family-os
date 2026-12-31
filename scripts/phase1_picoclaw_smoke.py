"""End-to-end local smoke using the real FamilyOS build and synthetic providers."""

import base64
from itertools import count
import json
import os
import queue
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from phase0_picoclaw_probe import BOT, GROUP, PNG, MockHandler, message

ROOT = Path(__file__).resolve().parents[1]
TRANSACTION = {"type": "EXPENSE", "wallet": "HOUSEHOLD_SHARED", "category": "FOOD", "amount": "78rb"}


class FinanceMock(MockHandler):
    def do_POST(self):
        method = self.path.rsplit("/", 1)[-1]
        if method == "sendMessage":
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            message_id = next(self.server.message_ids)
            result = {"message_id": message_id, "date": 1,
                      "chat": {"id": data["chat_id"], "type": "private"}}
            self.send({"ok": True, "result": result})
            self.server.replies.put(data | {"message_id": message_id})
            return
        if method in {"answerCallbackQuery", "editMessageReplyMarkup"}:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if method == "answerCallbackQuery":
                self.server.answers.put(data)
                result = True
            else:
                self.server.edits.put(data)
                result = {"message_id": data["message_id"], "date": 1,
                          "chat": {"id": data["chat_id"], "type": "private"}}
            self.send({"ok": True, "result": result})
            return
        if self.path == "/v1/chat/completions":
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.chats.put(request)
            user = request["messages"][-1]["content"]
            if isinstance(user, list):
                assert user[1]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(PNG).decode()
                assert user[0]["text"] == "jajan istri"
                output = TRANSACTION | {
                    "date": "2026-12-30", "amount": 78000, "merchant": "Toko uji",
                    "subtotal": 80000, "discount": 3000, "tax": 1000, "shipping": 0, "fees": 0,
                    "items": [{"raw_name": "Beras", "quantity": "2", "unit": "kg",
                               "unit_price": 40000, "total": 80000, "category": "GROCERIES"}],
                }
            elif user == "buat identitas palsu":
                output = {"intent": "prepare", "data": TRANSACTION | {"actor_id": 111}}
            elif user == "jajan istri mie gacoan 15k":
                output = {"intent": "prepare", "data": TRANSACTION | {
                    "wallet": "WIFE_PERSONAL", "amount": "15k", "note": "mie gacoan",
                }}
            else:
                output = {"intent": "prepare", "data": TRANSACTION | {"note": user}}
            self.send({"choices": [{"message": {"content": json.dumps(output)}}],
                       "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
            return
        super().do_POST()


def run(binary, root, server):
    database = root / "finance.sqlite3"
    workspace = root / "workspace"
    config_path = root / "config.json"
    local_url = f"http://127.0.0.1:{server.server_port}"
    env = {
        "HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin",
        "PICOCLAW_CONFIG": str(config_path), "PICOCLAW_HOME": str(root / "picoclaw"),
        "FAMILYOS_PYTHON": sys.executable, "FAMILYOS_DATABASE": str(database),
        "FAMILYOS_TELEGRAM_USERS": "111,222", "FAMILYOS_TELEGRAM_GROUPS": str(GROUP["id"]),
        "FAMILYOS_TEST_LOOPBACK": "1",
        "AI_BASE_URL": local_url + "/v1", "AI_MODEL": "mock-text", "AI_API_KEY": "synthetic",
        "VISION_BASE_URL": local_url + "/v1", "VISION_MODEL": "mock-vision", "VISION_API_KEY": "synthetic",
    }
    subprocess.run([sys.executable, "-m", "familyos", "init"], env=env, cwd=ROOT, check=True)
    subprocess.run([sys.executable, "-m", "familyos", "health"], env=env, cwd=ROOT, check=True)
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    config = json.loads((ROOT / "picoclaw/config.example.json").read_text())
    config["agents"]["defaults"]["workspace"] = str(workspace)
    config["gateway"]["port"] = port
    config["gateway"]["log_level"] = "debug"
    config["channel_list"]["telegram"]["settings"] = {
        "token": "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "base_url": local_url,
    }
    config_path.write_text(json.dumps(config))
    sequence = count(1)

    def group(number, actor, text):
        tag = "@phase_probe_bot"
        return message(number, actor, tag + " " + text, True,
                       entities=[{"type": "mention", "offset": 0, "length": len(tag)}])

    def exchange(update, chat, contains):
        server.updates.put(update | {"update_id": next(sequence)})
        reply = server.replies.get(timeout=10)
        assert int(reply["chat_id"]) == chat and contains in reply["text"], reply
        return reply

    def button(reply):
        [[confirm, cancel, edit]] = reply["reply_markup"]["inline_keyboard"]
        assert confirm["text"] == "Konfirmasi" and "/konfirmasi" not in reply["text"]
        assert cancel["text"] == "Batal" and len(cancel["callback_data"].encode("ascii")) <= 64
        assert edit["text"] == "Edit" and len(edit["callback_data"].encode("ascii")) <= 64
        data = confirm["callback_data"]
        assert len(data.encode("ascii")) <= 64 and data.rsplit(":", 1)[-1] not in reply["text"]
        return data

    def click(number, actor, chat, data, *, success, action="confirm", message_id=None):
        message_id = number if message_id is None else message_id
        update = {"callback_query": {
            "id": str(number), "from": {"id": actor, "first_name": "Probe User", "is_bot": False},
            "message": {"message_id": message_id, "date": 1, "chat": chat},
            "chat_instance": "synthetic", "data": data,
        }}
        server.updates.put(update | {"update_id": next(sequence)})
        answer = server.answers.get(timeout=10)
        assert answer["callback_query_id"] == str(number), answer
        if success:
            expected_answer, expected_reply = {
                "confirm": ("Transaksi tercatat.", "Transaksi tercatat"),
                "cancel": ("Transaksi dibatalkan.", "dibatalkan"),
                "wallet": ("", "Periksa ringkasan"),
                "record": ("", "kirim foto struk"),
                "fields": ("", "Pilih bagian yang ingin diubah"),
                "prompt": ("", "Balas pesan ini"),
            }[action]
            assert answer.get("text", "") == expected_answer and not answer.get("show_alert"), answer
            reply = server.replies.get(timeout=10)
            assert reply["chat_id"] == chat["id"] and expected_reply in reply["text"], reply
            if action in {"confirm", "cancel", "wallet"}:
                edit = server.edits.get(timeout=10)
                assert edit["chat_id"] == chat["id"] and edit["message_id"] == message_id, edit
            return reply
        else:
            assert answer.get("show_alert") and answer.get("text"), answer
            assert server.replies.empty() and server.edits.empty()

    def reply_to_prompt(number, actor, prompt, value, *, group_chat=False):
        assert "Kode balasan" not in prompt["text"]
        original = {"message_id": prompt["message_id"], "date": 1, "from": BOT, "text": prompt["text"],
                    "chat": GROUP if group_chat else {"id": actor, "type": "private"}}
        return message(number, actor, value, group_chat, reply_to_message=original)

    def assert_quiet(update):
        requests = server.chats.qsize()
        server.updates.put(update | {"update_id": next(sequence)})
        time.sleep(0.55)
        assert server.replies.empty() and server.chats.qsize() == requests

    def start(output):
        server.poll.clear()
        child = subprocess.Popen([binary, "--no-color", "gateway"], env=env, cwd=ROOT,
                                 stdout=output, stderr=subprocess.STDOUT)
        assert server.poll.wait(10), "gateway tidak menjalankan poller"
        return child

    def stop(child):
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

    group_id = GROUP["id"]
    with (root / "gateway.log").open("w") as output:
        child = start(output)
        try:
            first = message(1, 111, "beras DM suami")
            husband = first["message"]["chat"]
            wife = message(2, 222, "")["message"]["chat"]
            confirm = button(exchange(first, 111, "Periksa ringkasan"))
            assert button(exchange(first, 111, "Periksa ringkasan")) == confirm
            assert server.chats.qsize() == 1, "replay menimbulkan panggilan model tambahan"
            click(2, 222, wife, confirm, success=False)
            click(3, 111, GROUP, confirm, success=False)
            exchange(message(4, 222, "buat identitas palsu"), 222, "Rincian belum dapat dibaca")
            click(5, 111, husband, confirm, success=True)
            click(6, 111, husband, confirm, success=True)
            exchange(group(7, 111, "/terakhir"), group_id, "Belum ada")
            exchange(message(8, 222, "/terakhir"), 222, "Belum ada")
            group_confirm = button(exchange(group(9, 222, "beras grup"), group_id, "Periksa ringkasan"))
            click(9, 111, GROUP, group_confirm, success=False)
            click(10, 222, GROUP, group_confirm, success=True)
            other_group = group(11, 111, "grup lain")
            other_group["message"]["chat"] = {**GROUP, "id": -100999}
            assert_quiet(other_group)
            assert_quiet(message(12, 9991, "pengguna luar"))
            assert_quiet(message(13, 111, "grup tanpa mention", True))
            assert_quiet(message(14, 111, confirm, forward_origin={
                "type": "hidden_user", "date": 1, "sender_user_name": "Uji",
            }))
            help_reply = exchange(message(30, 111, "/help"), 111, "Cara pakai FamilyOS")
            assert "JSON" not in help_reply["text"]
            [[catat]] = help_reply["reply_markup"]["inline_keyboard"]
            assert catat["text"] == "Catat"
            click(31, 111, husband, catat["callback_data"], success=True, action="record")
            choices = exchange(message(15, 111, "", caption="/catat jajan istri", photo=[{
                "file_id": "synthetic", "file_unique_id": "synthetic", "width": 1, "height": 1,
            }]), 111, "Pilih dompet")
            assert "/pilihdompet" not in choices["text"]
            [[husband_choice], [shared_choice]] = choices["reply_markup"]["inline_keyboard"]
            assert husband_choice["text"] == "Dompet suami" and shared_choice["text"] == "Kas bersama"
            wallet_data = shared_choice["callback_data"]
            click(15, 111, GROUP, wallet_data, success=False, message_id=100)
            photo = click(16, 111, husband, wallet_data, success=True, action="wallet", message_id=100)
            assert "Pengeluaran · Kas bersama" in photo["text"] and "Sembako" in photo["text"]
            photo_confirm = button(photo)
            manual = exchange(message(17, 111, "/catat suami jajan teh botol sosro 4000"),
                              111, "Pengeluaran · Dompet suami · Rp4.000")
            assert "Catatan: teh botol sosro" in manual["text"]
            manual_confirm = button(manual)
            cancel_data = manual["reply_markup"]["inline_keyboard"][0][1]["callback_data"]
            click(21, 222, wife, cancel_data, success=False, message_id=100)
            click(22, 111, husband, cancel_data, success=True, action="cancel", message_id=100)
            click(23, 111, husband, manual_confirm, success=False, message_id=100)
            text_choices = exchange(message(18, 111, "jajan istri mie gacoan 15k"), 111, "Pilih dompet")
            [[husband_choice], [shared_choice]] = text_choices["reply_markup"]["inline_keyboard"]
            assert husband_choice["text"] == "Dompet suami" and shared_choice["text"] == "Kas bersama"
            text_pending = click(19, 111, husband, shared_choice["callback_data"],
                                 success=True, action="wallet", message_id=100)
            assert "Kas bersama · Rp15.000" in text_pending["text"]
            assert "Catatan: mie gacoan" in text_pending["text"]
            button(text_pending)
            edit_data = text_pending["reply_markup"]["inline_keyboard"][0][2]["callback_data"]
            fields = click(32, 111, husband, edit_data, success=True, action="fields")
            [[_, _, note]] = fields["reply_markup"]["inline_keyboard"]
            prompt = click(33, 111, husband, note["callback_data"], success=True, action="prompt")
            assert prompt["reply_markup"]["force_reply"] is True
            text_edited = exchange(reply_to_prompt(34, 111, prompt, "Mie Gacoan keluarga"), 111,
                                   "Catatan: Mie Gacoan keluarga")
            text_confirm = button(text_edited)
            click(20, 111, husband, text_confirm, success=True)
            group_recent = exchange(group(35, 222, "/terakhir"), group_id, "Rp78.000")
            [[correction]] = group_recent["reply_markup"]["inline_keyboard"]
            assert correction["text"].startswith("Koreksi ")
            fields = click(36, 222, GROUP, correction["callback_data"], success=True, action="fields")
            [[amount, _, _]] = fields["reply_markup"]["inline_keyboard"]
            prompt = click(37, 222, GROUP, amount["callback_data"], success=True, action="prompt")
            corrected = exchange(reply_to_prompt(38, 222, prompt, "80rb", group_chat=True),
                                 group_id, "Kas bersama · Rp80.000")
            exchange(group(39, 222, "/terakhir"), group_id, "Rp78.000")
            correction_confirm = button(corrected)
            click(40, 222, GROUP, correction_confirm, success=True)
            exchange(group(41, 222, "/terakhir"), group_id, "Rp80.000")
            wallets = exchange(group(42, 222, "/dompet"), group_id, "• Kas bersama")
            assert "HOUSEHOLD_SHARED" not in wallets["text"]
            categories = exchange(group(43, 222, "/kategori"), group_id, "• Makan dan minum")
            assert "FOOD" not in categories["text"]
            report = exchange(group(44, 222, "/bulanini Kas bersama"), group_id, "Dompet: Kas bersama")
            assert "HOUSEHOLD_SHARED" not in report["text"]
            assert server.media.is_set()
            status = Path(f"/proc/{child.pid}/status").read_text()
            rss = next(line.split(":", 1)[1].strip() for line in status.splitlines() if line.startswith("VmHWM:"))
        finally:
            stop(child)
        # Let an open mock getUpdates request from the terminated process drain.
        time.sleep(0.3)
        child = start(output)
        try:
            click(16, 111, husband, photo_confirm, success=True)
        finally:
            stop(child)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM transactions WHERE status='CONFIRMED'").fetchone() == (5,)
        assert connection.execute("SELECT COUNT(*) FROM audit_logs WHERE action='CONFIRM'").fetchone() == (5,)
        assert connection.execute("SELECT COUNT(*) FROM audit_logs WHERE action='CANCEL'").fetchone() == (2,)
        assert connection.execute("SELECT amount FROM transactions WHERE status='CANCELLED' AND superseded_by IS NULL"
                                  ).fetchone() == (4000,)
        assert connection.execute("SELECT SUM(amount) FROM transactions WHERE status='CONFIRMED' AND superseded_by IS NULL"
                                  ).fetchone() == (251000,)
        assert connection.execute("SELECT raw_name, unit_price, total, category_code FROM transaction_items").fetchone() == (
            "Beras", 40000, 80000, "GROCERIES",
        )
        assert connection.execute("SELECT COUNT(*), SUM(input_tokens) FROM provider_usage").fetchone() == (5, 50)
    calls = list(server.chats.queue)
    assert len(calls) == 5
    assert not any("/konfirmasi" in json.dumps(call["messages"][-1]) for call in calls)
    log = (root / "gateway.log").read_text()
    secrets = (data.rsplit(":", 1)[-1] for data in (confirm, group_confirm, photo_confirm, text_confirm))
    assert all(value not in log for value in ("beras DM suami", "Toko uji", "AAAAAAAAAAAA", *secrets))
    print("Smoke PicoClaw lulus: tombol di DM dan grup, akses ditolak, replay, foto, restart, dan penggunaan AI.")
    print(f"PicoClaw peak RSS lokal: {rss}. SQLite setelah smoke: {database.stat().st_size} byte.")


def main():
    binary = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="familyos-phase1-") as directory:
        with ThreadingHTTPServer(("127.0.0.1", 0), FinanceMock) as server:
            server.message_ids = count(100)
            server.updates, server.chats, server.replies = queue.Queue(), queue.Queue(), queue.Queue()
            server.answers, server.edits = queue.Queue(), queue.Queue()
            server.poll, server.media = threading.Event(), threading.Event()
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                run(binary, Path(directory), server)
            except Exception:
                log = Path(directory) / "gateway.log"
                if log.exists():
                    print(log.read_text(), file=sys.stderr)
                raise
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
