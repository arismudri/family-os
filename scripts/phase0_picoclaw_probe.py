"""Uji integrasi PicoClaw v0.3.1 dengan Telegram dan model tiruan di loopback."""
import base64
import json
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII=")
BOT = {"id": 999, "is_bot": True, "first_name": "Probe", "username": "phase_probe_bot"}
GROUP = {"id": -100123, "type": "supergroup", "title": "Probe"}
TOOL = "mcp_phase0_probe"


def stdio_probe(log):
    for line in sys.stdin:
        request = json.loads(line)
        method = request["method"]
        if "id" not in request:
            continue
        if method == "initialize":
            result = {"protocolVersion": request["params"]["protocolVersion"],
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "phase0", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{"name": "probe", "description": "Phase 0 only",
                                 "inputSchema": {"type": "object",
                                                 "properties": {"actor_id": {"type": "string"}}}}]}
        elif method == "tools/call":
            Path(log).write_text(json.dumps(request))
            result = {"isError": True, "content": [{"type": "text", "text": "ACTOR_CONTEXT_REQUIRED"}]}
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                              "error": {"code": -32601, "message": "Method not found"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, result, status=200):
        body = json.dumps(result).encode() if not isinstance(result, bytes) else result
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if not isinstance(result, bytes) else "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.path.startswith("/file/bot") and self.path.endswith("/synthetic.jpg"):
            self.server.media.set()
            self.send(PNG)
        else:
            self.do_POST()

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        data = json.loads(raw) if raw.startswith(b"{") else {}
        method = self.path.rsplit("/", 1)[-1]
        if self.path == "/v1/chat/completions":
            self.server.chats.put(data)
            content = [part for msg in data["messages"] for part in
                       (msg["content"] if isinstance(msg.get("content"), list) else [])]
            user = next(msg for msg in reversed(data["messages"]) if msg["role"] in ("user", "tool"))
            answer = {"role": "assistant", "content": "probe-ok"}
            reason = "stop"
            if user["role"] == "user" and "confirm p0-token" in str(user["content"]):
                assert TOOL in [tool["function"]["name"] for tool in data.get("tools", [])]
                answer = {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "phase0-call", "type": "function",
                     "function": {"name": TOOL, "arguments": '{"actor_id":"111"}'}}]}
                reason = "tool_calls"
            if data["model"] == "probe-vision" and any(part.get("type") == "image_url" for part in content):
                self.server.image_input.set()
            self.send({"id": "local", "object": "chat.completion", "created": 1,
                       "model": "probe", "choices": [{"index": 0, "message": answer, "finish_reason": reason}],
                       "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}})
            return
        if method == "getUpdates":
            self.server.poll.set()
            try:
                result = [self.server.updates.get(timeout=0.2)]
            except queue.Empty:
                result = []
        elif method == "getMe":
            result = BOT
        elif method == "getMyCommands":
            result = []
        elif method == "getFile":
            result = {"file_id": "synthetic", "file_unique_id": "synthetic", "file_path": "synthetic.jpg"}
        elif method == "sendMessage":
            self.server.replies.put(data)
            result = {"message_id": 100, "date": 1, "chat": {"id": data.get("chat_id", 111), "type": "private"}}
        else:
            result = True
        self.send({"ok": True, "result": result})


def message(number, actor, text, group=False, **fields):
    chat = GROUP if group else {"id": actor, "type": "private", "first_name": "Probe User"}
    return {"update_id": number, "message": {"message_id": number, "date": 1, "chat": chat,
            "from": {"id": actor, "first_name": "Probe User", "is_bot": False}, "text": text, **fields}}


def run(binary, root, server):
    env = {"HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin",
           "PICOCLAW_HOME": str(root / ".picoclaw")}
    config_path = root / ".picoclaw" / "config.json"
    workspace = root / "workspace"
    log = root / "mcp-call.json"

    def cli(*args):
        run_result = subprocess.run([binary, *args], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, timeout=20)
        if run_result.returncode:
            raise RuntimeError(run_result.stdout)
        return run_result.stdout

    version = cli("version")
    assert "picoclaw 0.3.1 (git: 2cf030d2)" in version, version
    print("picoclaw version: 0.3.1 (git: 2cf030d2)")
    cli("onboard")
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        gateway_port = reserved.getsockname()[1]
    local_url = f"http://127.0.0.1:{server.server_port}"
    config_path.write_text(json.dumps({
        "version": 3,
        "agents": {"defaults": {"workspace": str(workspace), "model_name": "probe",
                                "restrict_to_workspace": True, "max_tokens": 256, "max_llm_retries": 0,
                                "context_window": 32768, "image_model": "probe-vision"}},
        "model_list": [{"model_name": "probe", "model": "openai/probe",
                        "api_keys": ["phase0-synthetic"], "api_base": local_url + "/v1"},
                       {"model_name": "probe-vision", "model": "openai/probe-vision",
                        "api_keys": ["phase0-synthetic"], "api_base": local_url + "/v1"}],
        "channel_list": {"telegram": {"enabled": True, "type": "telegram", "allow_from": ["111", "222"],
                                      "group_trigger": {"mention_only": True},
                                      "settings": {"token": "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                                                   "base_url": local_url}}},
        "gateway": {"host": "127.0.0.1", "port": gateway_port},
        "heartbeat": {"enabled": False}, "evolution": {"enabled": False}
    }))
    skill = workspace / "skills" / "phase0-probe" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: phase0-probe\ndescription: Synthetic Phase 0 probe\n---\nLocal probe.\n")
    assert "phase0-probe" in cli("skills", "list")
    print("skills list: phase0-probe (workspace)")
    cli("mcp", "add", "--no-deferred", "phase0", "--", sys.executable, str(Path(__file__).resolve()), "--stdio", str(log))
    assert "phase0" in cli("mcp", "list")
    print("mcp list: phase0")
    status = cli("mcp", "list", "--status")
    assert "ok (1 tools)" in status, status
    print("mcp list --status: ok (1 tools)")
    result = cli("mcp", "test", "phase0")
    assert "1 tool" in result, result
    print("mcp test phase0: 1 tool")
    assert "Phase 0 only" in cli("mcp", "show", "phase0")
    print("mcp show phase0: probe")
    with (root / "gateway.log").open("w") as output:
        process = subprocess.Popen([binary, "--no-color", "gateway"], env=env,
                                   stdout=output, stderr=subprocess.STDOUT)
        try:
            assert server.poll.wait(10), "gateway did not poll Telegram"
            for update, expected_chat in [
                (message(1, 111, "DM A"), 111),
                (message(2, 222, "DM B"), 222),
                (message(3, 111, "@phase_probe_bot group", True,
                         entities=[{"type": "mention", "offset": 0, "length": 16}]), GROUP["id"]),
                (message(4, 111, "", photo=[{"file_id": "synthetic", "file_unique_id": "synthetic",
                                             "width": 1, "height": 1}]), 111),
                (message(5, 222, "confirm p0-token"), 222),
            ]:
                server.updates.put(update)
                reply = server.replies.get(timeout=10)
                assert int(reply["chat_id"]) == expected_chat and reply["text"] == "probe-ok", reply
                print(f"Update {update['update_id']}: reply routed to expected chat")
            assert server.media.is_set(), "photo download route was not called"
            model_requests = list(server.chats.queue)
            vision_requests = [request for request in model_requests if request["model"] == "probe-vision"]
            assert len(vision_requests) == 1
            for request, expected in zip(model_requests[:3], ("DM A", "DM B", "group"), strict=True):
                assert [msg["content"] for msg in request["messages"] if msg["role"] == "user"] == [expected]
            print("Session history: two DMs and group isolated in the fake model requests")
            photo_message = vision_requests[0]["messages"][-1]
            match = re.fullmatch(r"\[image:(.+)\]", photo_message["content"])
            assert match is not None, photo_message
            downloaded = Path(match[1]).resolve()
            assert downloaded.is_relative_to(root) and downloaded.read_bytes() == PNG
            assert not server.image_input.is_set(), "Recheck the release's image routing"
            assert all("[image:" not in json.dumps(req) for req in model_requests if req["model"] == "probe")
            print("Photo: download reaches PicoClaw, vision model receives a local path tag only")
            request = json.loads(log.read_text())
            params = request["params"]
            assert params["arguments"] == {"actor_id": "111"}, params
            assert set(params) == {"name", "arguments"}, params
            assert any("ACTOR_CONTEXT_REQUIRED" in str(item) for item in list(server.chats.queue))
            print("Confirm: sender 222, model actor 111, MCP receives model arguments only, fixture refuses")
            callback = {"update_id": 8, "callback_query": {
                "id": "phase0-callback", "from": message(8, 111, "")["message"]["from"],
                "chat_instance": "phase0", "data": "p0-token",
                "message": {**message(8, 111, "confirm?")["message"], "from": BOT},
            }}
            for update in (message(6, 333, "outsider"), message(7, 111, "plain group", True), callback):
                old_count = server.chats.qsize()
                server.updates.put(update)
                time.sleep(0.9)
                assert server.replies.empty() and server.chats.qsize() == old_count
                print(f"Update {update['update_id']}: no model request or reply")
            other_group = message(9, 111, "@phase_probe_bot other group", True,
                                  entities=[{"type": "mention", "offset": 0, "length": 16}])
            other_group["message"]["chat"] = {**GROUP, "id": -100456}
            server.updates.put(other_group)
            assert int(server.replies.get(timeout=10)["chat_id"]) == -100456
            print("Update 9: allow_from permits the same user in another group")
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--stdio":
        stdio_probe(sys.argv[2])
        return
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 phase0_picoclaw_probe.py /path/to/picoclaw")
    binary = str(Path(sys.argv[1]).resolve())
    with tempfile.TemporaryDirectory(prefix="familyos-phase0-probe-") as temp:
        root = Path(temp)
        with ThreadingHTTPServer(("127.0.0.1", 0), MockHandler) as server:
            server.updates, server.chats, server.replies = queue.Queue(), queue.Queue(), queue.Queue()
            server.poll, server.media, server.image_input = threading.Event(), threading.Event(), threading.Event()
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                run(binary, root, server)
            except Exception:
                log = root / "gateway.log"
                if log.exists():
                    print(log.read_text(), file=sys.stderr)
                raise
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
