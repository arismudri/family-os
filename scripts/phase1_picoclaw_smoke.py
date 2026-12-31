"""End-to-end local smoke using the real FamilyOS build and synthetic providers."""

import base64
from itertools import count
import json
import os
import queue
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from phase0_picoclaw_probe import GROUP, PNG, MockHandler, message

ROOT = Path(__file__).resolve().parents[1]
TRANSACTION = {"type": "EXPENSE", "wallet": "HOUSEHOLD_SHARED", "category": "FOOD", "amount": "78rb"}


class FinanceMock(MockHandler):
    def do_POST(self):
        if self.path == "/v1/chat/completions":
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.chats.put(request)
            user = request["messages"][-1]["content"]
            if isinstance(user, list):
                assert user[1]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(PNG).decode()
                assert user[0]["text"] == "belanja keluarga"
                output = TRANSACTION | {
                    "date": "2026-12-30", "amount": 78000, "merchant": "Toko uji",
                    "subtotal": 80000, "discount": 3000, "tax": 1000, "shipping": 0, "fees": 0,
                    "items": [{"raw_name": "Beras", "quantity": "2", "unit": "kg",
                               "unit_price": 40000, "total": 80000, "category": "GROCERIES"}],
                }
            elif user == "buat identitas palsu":
                output = {"intent": "prepare", "data": TRANSACTION | {"actor_id": 111}}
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
        return reply["text"]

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
            private = exchange(first, 111, "/konfirmasi")
            confirm = re.search(r"/konfirmasi [\w-]+ [\w-]+", private)[0]
            exchange(first, 111, confirm)
            assert server.chats.qsize() == 1, "replay menimbulkan panggilan model tambahan"
            exchange(message(2, 222, confirm), 222, "tidak ditemukan")
            exchange(group(3, 111, confirm), group_id, "tidak ditemukan")
            exchange(message(4, 222, "buat identitas palsu"), 222, "Rincian belum dapat dibaca")
            exchange(message(5, 111, confirm), 111, "Transaksi tercatat")
            exchange(message(6, 111, confirm), 111, "Transaksi tercatat")
            exchange(group(7, 111, "/terakhir"), group_id, "Belum ada")
            exchange(message(8, 222, "/terakhir"), 222, "Belum ada")
            group_pending = exchange(group(9, 222, "beras grup"), group_id, "/konfirmasi@phase_probe_bot")
            group_confirm = re.search(r"/konfirmasi@phase_probe_bot [\w-]+ [\w-]+", group_pending)[0]
            exchange(message(10, 222, group_confirm, True, entities=[{
                "type": "bot_command", "offset": 0, "length": len(group_confirm.split()[0]),
            }]), group_id, "Transaksi tercatat")
            other_group = group(11, 111, "grup lain")
            other_group["message"]["chat"] = {**GROUP, "id": -100999}
            assert_quiet(other_group)
            assert_quiet(message(12, 9991, "pengguna luar"))
            assert_quiet(message(13, 111, "grup tanpa mention", True))
            assert_quiet(message(14, 111, confirm, forward_origin={
                "type": "hidden_user", "date": 1, "sender_user_name": "Uji",
            }))
            photo = exchange(message(15, 111, "", caption="/catat belanja keluarga", photo=[{
                "file_id": "synthetic", "file_unique_id": "synthetic", "width": 1, "height": 1,
            }]), 111, "Pengeluaran · Kas bersama")
            assert "Sembako" in photo and "/pilihdompet" not in photo
            photo_confirm = re.search(r"/konfirmasi [\w-]+ [\w-]+", photo)[0]
            assert server.media.is_set()
            status = Path(f"/proc/{child.pid}/status").read_text()
            rss = next(line.split(":", 1)[1].strip() for line in status.splitlines() if line.startswith("VmHWM:"))
        finally:
            stop(child)
        # Let an open mock getUpdates request from the terminated process drain.
        time.sleep(0.3)
        child = start(output)
        try:
            exchange(message(16, 111, photo_confirm), 111, "Transaksi tercatat")
        finally:
            stop(child)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM transactions WHERE status='CONFIRMED'").fetchone() == (3,)
        assert connection.execute("SELECT SUM(amount) FROM transactions WHERE status='CONFIRMED'").fetchone() == (234000,)
        assert connection.execute("SELECT raw_name, unit_price, total, category_code FROM transaction_items").fetchone() == (
            "Beras", 40000, 80000, "GROCERIES",
        )
        assert connection.execute("SELECT COUNT(*), SUM(input_tokens) FROM provider_usage").fetchone() == (4, 40)
    calls = list(server.chats.queue)
    assert len(calls) == 4
    assert not any("/konfirmasi" in json.dumps(call["messages"][-1]) for call in calls)
    log = (root / "gateway.log").read_text()
    assert all(value not in log for value in ("beras DM suami", "Toko uji", confirm, photo_confirm, "AAAAAAAAAAAA"))
    print("Smoke PicoClaw lulus: 2 DM, grup, akses ditolak, replay, foto, restart, dan pengukuran penggunaan.")
    print(f"PicoClaw peak RSS lokal: {rss}. SQLite setelah smoke: {database.stat().st_size} byte.")


def main():
    binary = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="familyos-phase1-") as directory:
        with ThreadingHTTPServer(("127.0.0.1", 0), FinanceMock) as server:
            server.updates, server.chats, server.replies = queue.Queue(), queue.Queue(), queue.Queue()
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
