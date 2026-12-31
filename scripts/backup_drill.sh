#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
drill="$(mktemp -d /tmp/familyos-restore-drill.XXXXXX)"
export GNUPGHOME="$drill/gnupg"
cleanup() {
    gpgconf --kill gpg-agent
    rm -rf "$drill"
}
trap cleanup EXIT
mkdir -m 700 "$GNUPGHOME" "$drill/offsite"
export FAMILYOS_DATABASE="$drill/active.sqlite3"
export FAMILYOS_TELEGRAM_USERS=111,222
export FAMILYOS_TELEGRAM_GROUPS=-100123
export FAMILYOS_BACKUP_RECIPIENT=drill@familyos.invalid
gpg --batch --pinentry-mode loopback --passphrase '' --quiet \
    --quick-generate-key "$FAMILYOS_BACKUP_RECIPIENT" default default 1d
python3 -m familyos init
python3 - <<'PY'
import os
from familyos.db import Database
from familyos.finance import Context, Finance

service = Finance(Database(os.environ["FAMILYOS_DATABASE"]))
pending = service.prepare(Context(111, 111, "private", 1), {
    "type": "EXPENSE", "wallet": "HOUSEHOLD_SHARED", "amount": 78000,
})
service.confirm(Context(111, 111, "private", 2), pending["pending_id"], pending["token"])
PY
archive="$(python3 -m familyos backup "$drill/offsite")"
touch "$drill/offsite/familyos-20000101T030000000000Z.sqlite3.gpg"
python3 -m familyos backup "$drill/offsite" --retention-days 1 >/dev/null
test ! -e "$drill/offsite/familyos-20000101T030000000000Z.sqlite3.gpg"
python3 -m familyos --database "$drill/restored.sqlite3" restore "$drill/offsite/$archive"
python3 -m familyos --database "$drill/restored.sqlite3" health
if python3 -m familyos --database "$drill/restored.sqlite3" restore "$drill/offsite/$archive" 2>/dev/null; then
    exit 1
fi
python3 - "$drill/restored.sqlite3" <<'PY'
import sqlite3
import sys

with sqlite3.connect(sys.argv[1]) as connection:
    assert connection.execute("SELECT status, amount FROM transactions").fetchone() == ("CONFIRMED", 78000)
    assert connection.execute("SELECT token, used_at IS NOT NULL FROM pending_confirmations").fetchone() == (None, 1)
print("Drill backup terenkripsi, retensi, restore, dan cek transaksi lulus.")
PY
