"""Build the FamilyOS Telegram ingress on the verified PicoClaw source."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

COMMIT = "2cf030d2fd3b871d7ec17e3be34c24688aac76da"
ROOT = Path(__file__).resolve().parents[1]


def build(source, output):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if revision != COMMIT or subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=all"], cwd=source,
    ).strip():
        raise SystemExit("Gunakan checkout PicoClaw v0.3.1 yang bersih pada commit terverifikasi.")
    original = source / "pkg/channels/telegram/telegram.go"
    hook = """bh.HandleMessage(func(ctx *th.Context, message telego.Message) error {
		return c.handleMessage(ctx, &message)
	}, th.AnyMessage())"""
    polling = "UpdatesViaLongPolling(c.ctx, &telego.GetUpdatesParams{"
    code = original.read_text()
    if code.count(hook) != 1 or code.count(polling) != 1:
        raise SystemExit("Titik masuk Telegram berbeda dari versi yang diverifikasi.")
    with tempfile.TemporaryDirectory(prefix="familyos-overlay-") as directory:
        temp = Path(directory)
        modified = temp / "telegram.go"
        registration = "c.startCommandRegistration(c.ctx, commands.BuiltinDefinitions())"
        telego_logger = 'telego.WithLogger(logger.NewLogger("telego"))'
        if code.count(registration) != 1 or code.count(telego_logger) != 1:
            raise SystemExit("Registrasi perintah berbeda dari versi yang diverifikasi.")
        code = code.replace(hook, hook.replace("c.handleMessage", "c.handleFamilyOS") + """
	bh.HandleCallbackQuery(func(ctx *th.Context, query telego.CallbackQuery) error {
		return c.handleFamilyOSCallback(ctx, query)
	})""")
        code = code.replace(polling, polling + '\n\t\tAllowedUpdates: []string{"message", "callback_query"},')
        code = code.replace(telego_logger, "telego.WithDiscardLogger()")
        code = code.replace(registration,
                            "c.registerFunc = c.registerFamilyOSCommands\n"
                            "\tc.startCommandRegistration(c.ctx, familyOSCommands)")
        modified.write_text(code)
        ingress = temp / "familyos.go"
        ingress.write_bytes((ROOT / "picoclaw/familyos.go.overlay").read_bytes())
        overlay = temp / "overlay.json"
        overlay.write_text(json.dumps({"Replace": {
            str(original): str(modified),
            str(original.with_name("familyos.go")): str(ingress),
        }}))
        env = os.environ | {"CGO_ENABLED": "0"}
        subprocess.run(
            ["go", "build", "-overlay", str(overlay), "-tags", "goolm,stdjson",
             "-trimpath", "-ldflags", "-X github.com/sipeed/picoclaw/pkg/config.Version=0.3.1-familyos "
             "-X github.com/sipeed/picoclaw/pkg/config.GitCommit=2cf030d2",
             "-o", str(output), "./cmd/picoclaw"],
            cwd=source, env=env, check=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
