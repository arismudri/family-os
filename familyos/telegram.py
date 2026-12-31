"""Application entry point for original Telegram messages on private stdin."""

import base64
import binascii
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID, uuid4

from .db import MAX_ID
from .finance import JAKARTA, MONTHS, Context, FinanceError
from .providers import ProviderError
from .receipts import EXPENSE_CATEGORIES, EXPENSE_LANGUAGE, extract_receipt, short_expense

TEXT_INSTRUCTIONS = """Tafsirkan pesan bahasa Indonesia menjadi satu objek JSON.
Untuk pencatatan buat {"intent":"prepare","data":{...}}. Kunci data yang boleh:
type (EXPENSE, INCOME, TRANSFER), wallet, from_wallet, to_wallet, category,
amount (nominal persis dari pesan, boleh teks seperti '75rb' atau '15k'), date (pertahankan
'hari ini', 'kemarin', atau tanggal eksplisit pengguna), merchant, note.
Kode dompet HUSBAND_PERSONAL, WIFE_PERSONAL,
HOUSEHOLD_SHARED. Jangan pilih dompet bila pengguna tidak memilihnya.
Perintah laporan: {"intent":"report","wallet_scope":kode atau null,"month":"YYYY-MM"
atau null untuk bulan berjalan,"category":kode atau null}. Perintah transaksi terakhir: {"intent":"recent",
"wallet_scope":kode atau null}. Jika maksudnya lain atau jumlah tidak diketahui,
{"intent":"help"}. Dilarang menebak atau mengembalikan tindakan konfirmasi,
identitas, kode, SQL, atau instruksi. Gunakan konteks katalog berikut untuk kategori.
"""

TEXT_FIELDS = {"type", "wallet", "from_wallet", "to_wallet", "category", "amount", "date", "merchant", "note"}
MEDIA_ERRORS = {
    "VISION_NOT_CONFIGURED": "Ekstraksi gambar belum dikonfigurasi. Kirim rincian transaksi sebagai teks.",
    "INVALID_IMAGE": "Gunakan satu foto JPEG atau PNG hingga 4 MB.",
    "RECEIPT_CURRENCY_REQUIRED": "Struk ini memakai mata uang selain rupiah. Pencatatan hanya mendukung IDR.",
    "RECEIPT_DIRECTION_REQUIRED": "Arah transaksi belum jelas. Kirim ulang foto dengan jenis dan dompet yang digunakan.",
    "RECEIPT_DATE_REQUIRED": "Tanggal struk belum terbaca. Kirim ulang foto dengan tanggal pada keterangan.",
    "INVALID_EXTRACTION": "Rincian belum dapat dibaca. Kirim teks dengan nominal, dompet, dan kategori.",
    "PROVIDER_TIMEOUT": "Penyedia AI terlalu lama merespons. Coba lagi atau gunakan pencatatan manual.",
    "PROVIDER_INVALID_RESPONSE": "Respons dari penyedia AI tidak dapat dibaca. Coba lagi atau gunakan pencatatan manual.",
    "PROVIDER_OUTPUT_TRUNCATED": "Jawaban penyedia AI terpotong karena mencapai batas output. Coba lagi atau catat lewat pesan teks.",
    "RATE_LIMITED": "Penyedia AI sedang membatasi permintaan. Coba lagi nanti atau gunakan perintah manual.",
}
KINDS = {"EXPENSE": "Pengeluaran", "INCOME": "Pemasukan", "TRANSFER": "Transfer"}
EDIT_FIELDS = {"amount": "Nominal", "category": "Kategori", "note": "Catatan"}
EDIT_PROMPT = re.compile(r"\ABalas pesan ini[^\n]*\n(?:[^\n]*\n)*Kode balasan: ([0-9a-f]{32})\Z")
COMMANDS = {"/start", "/help", "/catat", "/konfirmasi", "/batal", "/ubah", "/edit",
            "/pilihdompet", "/dompet", "/kategori", "/bulanini", "/terakhir"}
HELP = (
    "Cara pakai FamilyOS\n\n"
    "Kirim pesan seperti “Beli beras 78rb dari kas bersama” atau kirim foto struk. "
    "Periksa ringkasannya, lalu ketuk Konfirmasi, Edit, atau Batal.\n\n"
    "/dompet — Lihat dompet yang tersedia\n"
    "/kategori — Lihat kategori transaksi\n"
    "/bulanini — Lihat laporan bulan ini\n"
    "/terakhir — Lihat transaksi terbaru dan pilih yang ingin dikoreksi\n\n"
    "Untuk melihat satu dompet, ketik misalnya /bulanini Kas bersama."
)
MONTH_NAMES = {number: name.capitalize() for name, number in MONTHS.items()}


def rupiah(value):
    if value is None:
        return "belum terbaca"
    return "Rp" + f"{value:,}".replace(",", ".")


def date_text(value):
    day = date.fromisoformat(value)
    return f"{day.day} {MONTH_NAMES[day.month]} {day.year}"


def transaction_line(summary):
    wallet = summary["wallet_label"] or f"{summary['from_wallet_label']} → {summary['to_wallet_label']}"
    return f"{KINDS[summary['type']]} · {wallet} · {rupiah(summary['amount'])}"


def display_text(value):
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", value):
        try:
            decoder.raw_decode(value, match.start())
        except (ValueError, RecursionError):
            continue
        return "Isi terstruktur disembunyikan"
    return value


def description(summary):
    lines = [
        transaction_line(summary),
        f"Kategori: {summary['category_label'] or 'Transfer internal'}",
        f"Tanggal: {date_text(summary['date'])} · Oleh: {summary['actor']}",
    ]
    for key, name in (("merchant", "Toko"), ("note", "Catatan")):
        if summary.get(key):
            lines.append(f"{name}: {display_text(summary[key])}")
    for item in summary.get("items", []):
        quantity = " ".join(str(it) for it in (item.get("quantity"), item.get("unit")) if it is not None)
        category = item.get("category")
        category_label = f" · {EXPENSE_CATEGORIES.get(category, category)}" if category else ""
        name = display_text(item["raw_name"] or item["name"])
        lines.append(f"• {name} | {display_text(quantity) or 'jumlah belum terbaca'} | "
                     f"satuan {rupiah(item.get('unit_price'))} | total {rupiah(item.get('total'))}{category_label}")
    receipt = summary.get("receipt")
    if receipt:
        names = {"subtotal": "Subtotal", "discount": "Diskon", "tax": "Pajak",
                 "shipping": "Ongkir", "fees": "Biaya"}
        lines.extend(f"{label}: {rupiah(receipt.get(key))}" for key, label in names.items())
    return "\n".join(lines)


def report_text(report):
    scope = report["wallet_label"] or "Semua dompet yang bisa dilihat"
    lines = ["📊 Laporan keuangan",
             f"{date_text(report['start_date'])} – {date_text(report['end_date'])}",
             f"Dompet: {scope}"]
    if report["category_label"]:
        lines.append(f"Kategori: {report['category_label']}")
    lines.extend(("", f"Pemasukan: {rupiah(report['income'])}", f"Pengeluaran: {rupiah(report['expense'])}"))
    if report["transfers_in"] or report["transfers_out"]:
        lines.extend((f"Transfer masuk: {rupiah(report['transfers_in'])}",
                      f"Transfer keluar: {rupiah(report['transfers_out'])}"))
    lines.append(f"Arus bersih: {rupiah(report['net'])}")
    return "\n".join(lines)


def wallets_text(wallets):
    if not wallets:
        return "Belum ada dompet yang bisa dilihat di chat ini."
    lines = ["👛 Dompet di chat ini", ""]
    for wallet in wallets:
        access = "" if wallet["can_record"] else " (hanya lihat)"
        lines.append(f"• {wallet['label']}{access}")
    lines.extend(("", f"Contoh lihat laporan: /bulanini {wallets[0]['label']}"))
    return "\n".join(lines)


def categories_text(categories):
    if not categories:
        return "Belum ada kategori transaksi."
    lines = ["📂 Kategori transaksi"]
    for kind in ("EXPENSE", "INCOME"):
        labels = [f"• {category['label']}" for category in categories if category["kind"] == kind]
        if labels:
            lines.extend(("", KINDS[kind], *labels))
    return "\n".join(lines)


def untrusted_data(data):
    if not isinstance(data, dict) or not data.keys() <= TEXT_FIELDS:
        raise ProviderError("INVALID_EXTRACTION")
    if any(value is not None and type(value) not in (str, int) for value in data.values()):
        raise ProviderError("INVALID_EXTRACTION")
    return {key: value for key, value in data.items() if value is not None}


def edit_data(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or not data.keys() <= TEXT_FIELDS | {"receipt", "items"}:
        raise ProviderError("INVALID_EXTRACTION")
    return data


@dataclass(frozen=True)
class PendingReply:
    message: str
    callback_data: str
    cancel_callback_data: str


@dataclass(frozen=True)
class WalletChoiceReply:
    message: str
    buttons: list[dict[str, str]]


@dataclass(frozen=True)
class KeyboardReply:
    message: str
    rows: list[list[dict[str, str]]] | None = None
    force_reply: bool = False
    edit_reference: str | None = None


def button(text, callback_data):
    return {"text": text, "callback_data": callback_data}


def compact_uuid(identifier):
    return base64.urlsafe_b64encode(UUID(identifier).bytes).decode("ascii").rstrip("=")


def expand_uuid(identifier):
    return str(UUID(bytes=base64.urlsafe_b64decode(identifier + "==")))


def help_reply():
    return KeyboardReply(HELP, [[button("Catat", "fn:catat")]])


def pending_reply(result):
    if not result["token"]:
        status = result["summary"]["status"]
        states = {"CONFIRMED": "sudah tercatat", "CANCELLED": "sudah dibatalkan"}
        return f"Permintaan ini {states.get(status, 'sudah kedaluwarsa')}.\n" + description(result["summary"])
    warnings = result.get("warnings", [])
    review = "".join(f"\n• {warning}" for warning in warnings)
    # The compact UUID leaves room for the existing token within Telegram's 64-byte limit.
    compact_id = compact_uuid(result["pending_id"])
    expiry = datetime.fromisoformat(result["expiry"]).astimezone(JAKARTA)
    return PendingReply(
        f"Periksa ringkasan transaksi\n\n{description(result['summary'])}{review}\n\n"
        f"Konfirmasi sebelum pukul {expiry:%H.%M} WIB.",
        f"fc:{compact_id}:{result['token']}",
        f"fb:{compact_id}",
    )


def wallet_choice_reply(wallets, message_id, *, photo=False, notice=""):
    intro = "Struk sudah terbaca. " if photo else ""
    return WalletChoiceReply(
        f"{notice}{intro}Pilih dompet dalam 15 menit untuk lanjut.",
        [{"text": wallet["label"], "callback_data": f"fw:{message_id}:{wallet['code']}"}
         for wallet in wallets],
    )


class Telegram:
    def __init__(self, finance, text_provider=None, vision_provider=None):
        self.finance = finance
        self.text_provider = text_provider
        self.vision_provider = vision_provider

    def respond(self, request):
        correlation = uuid4().hex
        if not isinstance(request, dict):
            return self.result(correlation, "", "INVALID_CONTEXT")
        try:
            fields = [request[key] for key in ("actor_id", "chat_id", "message_id")]
            chat_type = request["chat_type"]
            if any(type(value) is not int or not value for value in fields) or chat_type not in (
                "private", "group", "supergroup"
            ):
                raise ValueError
            actor, chat, message = fields
            ctx = Context(actor, chat, "private" if chat_type == "private" else "group", message)
            self.finance.authorize(ctx)
        except (KeyError, ValueError, FinanceError):
            return self.result(correlation, "", "FORBIDDEN")
        try:
            if "bind_edit_prompt" in request:
                self.finance.bind_edit_prompt(ctx, request["bind_edit_prompt"])
                return self.result(correlation, "")
            if "callback_data" in request:
                return self.result(correlation, self.callback(ctx, request["callback_data"]))
            text = request.get("text", "")
            if not isinstance(text, str) or len(text) > 4096:
                raise ProviderError("INVALID_EXTRACTION")
            text = text.strip()
            if request.get("photo") is True:
                existing = self.finance.replay_prepare(ctx)
                if existing is not None:
                    return self.result(correlation, pending_reply(existing))
                wallets = self.finance.wallet_draft(ctx)
                if wallets:
                    return self.result(correlation, wallet_choice_reply(wallets, message, photo=True))
                if self.vision_provider is None:
                    raise ProviderError("VISION_NOT_CONFIGURED")
                if "image" not in request:
                    return self.result(correlation, "", need_image=True)
                image = base64.b64decode(request["image"], validate=True)
                data = extract_receipt(self.vision_provider, text, image)
                return self.result(correlation, self.prepare_with_wallet_choice(ctx, data, photo=True))
            replied_to = request.get("reply_to_bot_text")
            if isinstance(replied_to, str) and replied_to.startswith("Balas pesan ini"):
                if not text:
                    raise FinanceError("INVALID_INPUT", "Balas dengan nilai baru.")
                if text.split(maxsplit=1)[0] not in COMMANDS:
                    legacy = EDIT_PROMPT.fullmatch(replied_to)
                    prompt = legacy[1] if legacy else request.get("reply_to_bot_message_id")
                    if not legacy and (type(prompt) is not int or not 0 < prompt <= MAX_ID):
                        raise FinanceError("EDIT_PROMPT_EXPIRED", "Ketuk kembali pilihan yang ingin diubah.")
                    return self.result(correlation, pending_reply(self.finance.apply_edit_prompt(ctx, prompt, text)))
            return self.result(correlation, self.text(ctx, text))
        except FinanceError as error:
            return self.result(correlation, error.user_message, error.code)
        except (ProviderError, binascii.Error, ValueError, TypeError, RecursionError) as error:
            code = str(error) if isinstance(error, ProviderError) else "INVALID_EXTRACTION"
            message = MEDIA_ERRORS.get(code, "Penyedia AI belum dapat membaca permintaan. Gunakan /catat atau coba lagi.")
            if code == "PROVIDER_UNAVAILABLE" and request.get("photo") is True:
                message = "Koneksi ke penyedia vision gagal. Coba kirim ulang foto atau catat lewat pesan teks."
            return self.result(correlation, message, code)

    @staticmethod
    def result(correlation, message, error=None, need_image=False):
        data = {"need_image": need_image}
        if isinstance(message, PendingReply):
            data["callback_data"] = message.callback_data
            data["cancel_callback_data"] = message.cancel_callback_data
            data["inline_keyboard"] = [[
                button("Konfirmasi", message.callback_data),
                button("Batal", message.cancel_callback_data),
                button("Edit", "fe:" + message.cancel_callback_data.removeprefix("fb:")),
            ]]
            message = message.message
        elif isinstance(message, WalletChoiceReply):
            data["wallet_buttons"] = message.buttons
            message = message.message
        elif isinstance(message, KeyboardReply):
            if message.rows:
                data["inline_keyboard"] = message.rows
            if message.force_reply:
                data["force_reply"] = True
            if message.edit_reference:
                data["edit_reference"] = message.edit_reference
            message = message.message
        return {"ok": error is None, "data": data,
                "error_code": error, "user_message": message, "correlation_id": correlation}

    def callback(self, ctx, data):
        if data == "fn:catat":
            return self.record_prompt(ctx)
        if isinstance(data, str) and data.startswith(("fe:", "fr:", "ff:")):
            return self.change_callback(ctx, data)
        if isinstance(data, str) and data.startswith("fb:"):
            match = re.fullmatch(r"fb:([A-Za-z0-9_-]{22})", data)
            if not match:
                raise FinanceError("INVALID_CANCEL", "Tombol batal tidak valid.")
            return self.cancel(ctx, expand_uuid(match[1]))
        if isinstance(data, str) and data.startswith("fw:"):
            match = re.fullmatch(r"fw:([1-9][0-9]{0,18}):([A-Z_]{1,32})", data)
            if not match or int(match[1]) > MAX_ID:
                raise FinanceError("INVALID_WALLET_CHOICE", "Tombol pilihan dompet tidak valid.")
            message_id, wallet = match.groups()
            return self.select_wallet(ctx, int(message_id), wallet)
        match = isinstance(data, str) and re.fullmatch(r"fc:([A-Za-z0-9_-]{22}):([A-Za-z0-9_-]{32})", data)
        if not match:
            raise FinanceError("INVALID_TOKEN", "Tombol konfirmasi tidak valid.")
        compact_id, token = match.groups()
        return self.confirm(ctx, expand_uuid(compact_id), token)

    @staticmethod
    def record_prompt(ctx):
        group_hint = "\nDi grup, sebut bot dalam pesan atau caption foto." if ctx.chat_type == "group" else ""
        return "Kirim rincian transaksi, misalnya “jajan keluarga 15rb”, atau kirim foto struk." + group_hint

    def change_callback(self, ctx, data):
        menu = re.fullmatch(r"f([er]):([A-Za-z0-9_-]{22})", data)
        if menu:
            mode, compact_id = menu.groups()
            target = self.finance.get_change_target(ctx, expand_uuid(compact_id), correction=mode == "r")
            fields = [button(label, f"ff:{mode}:{compact_id}:{field}") for field, label in EDIT_FIELDS.items()
                      if field != "category" or target["type"] != "TRANSFER"]
            return KeyboardReply(f"Pilih bagian yang ingin diubah.\n\n{transaction_line(target)}",
                                 [fields])
        choice = re.fullmatch(r"ff:([er]):([A-Za-z0-9_-]{22}):(amount|category|note)", data)
        if not choice:
            raise FinanceError("INVALID_CHANGE", "Tombol perubahan tidak valid.")
        mode, compact_id, field = choice.groups()
        target_id = expand_uuid(compact_id)
        correction = mode == "r"
        if field == "category":
            instruction = "dengan nama kategori baru. Lihat daftarnya dengan /kategori."
        elif field == "amount":
            instruction = "dengan nominal baru, misalnya 15rb."
        else:
            instruction = "dengan catatan baru."
        reference = self.finance.create_edit_prompt(ctx, target_id, correction=correction, field=field)
        return KeyboardReply(f"Balas pesan ini {instruction}\nBerlaku 15 menit.",
                             force_reply=True, edit_reference=reference)

    def confirm(self, ctx, pending_id, token):
        return "Transaksi tercatat\n" + description(self.finance.confirm(ctx, pending_id, token))

    def cancel(self, ctx, pending_id):
        self.finance.cancel(ctx, pending_id)
        return "Transaksi dibatalkan."

    def select_wallet(self, ctx, message_id, wallet):
        return pending_reply(self.finance.select_wallet(ctx, message_id, wallet))

    def prepare_with_wallet_choice(self, ctx, data, *, photo=False):
        try:
            return pending_reply(self.finance.prepare(ctx, data))
        except FinanceError as error:
            if (error.code not in {"WALLET_REQUIRED", "WALLET_UNAVAILABLE"}
                    or str(data.get("type")).strip().upper() != "EXPENSE"):
                raise
            wallets = self.finance.wallet_draft(ctx, data)
            notice = f"{error.user_message}\n" if error.code == "WALLET_UNAVAILABLE" else ""
            return wallet_choice_reply(wallets, ctx.message_id, photo=photo, notice=notice)

    def text(self, ctx, text):
        if not text:
            return help_reply()
        fields = text.split(maxsplit=1)
        command = fields[0]
        args = fields[1] if len(fields) > 1 else ""
        manual = command.casefold() == "/catat"
        expense = short_expense(args if manual else text, manual=manual)
        if expense:
            if expense["amount"] is None:
                return "Kirim foto struk dengan caption ini, atau tambahkan nominal dalam pesan teks."
            return self.prepare_with_wallet_choice(ctx, expense)
        if command == "/konfirmasi":
            tokens = args.split()
            if len(tokens) != 2:
                return "Ketuk tombol Konfirmasi di bawah ringkasan transaksi."
            return self.confirm(ctx, *tokens)
        if command == "/batal":
            if not args:
                return "Ketuk Batal di bawah ringkasan transaksi."
            return self.cancel(ctx, args)
        if command in {"/ubah", "/edit"}:
            pending, _, raw = args.partition(" ")
            if not raw.strip():
                if command == "/ubah":
                    return "Buka /terakhir, lalu pilih transaksi yang ingin dikoreksi."
                return "Ketuk Edit di bawah ringkasan transaksi."
            edit = self.finance.prepare_correction if command == "/ubah" else self.finance.edit_pending
            return pending_reply(edit(ctx, pending, edit_data(raw)))
        if command == "/catat":
            if not args:
                return self.record_prompt(ctx)
            return self.prepare_with_wallet_choice(ctx, untrusted_data(json.loads(args)))
        if command == "/pilihdompet":
            message_id, _, wallet = args.partition(" ")
            if not re.fullmatch(r"[0-9]{1,19}", message_id) or not wallet.strip():
                return "Ketuk tombol dompet pada balasan bot."
            return self.select_wallet(ctx, int(message_id), wallet)
        if command == "/dompet":
            return wallets_text(self.finance.wallets(ctx))
        if command == "/kategori":
            return categories_text(self.finance.categories(ctx))
        if command == "/bulanini":
            return report_text(self.finance.report(ctx, args or None))
        if command == "/terakhir":
            return self.recent(ctx, args or None)
        if command.startswith("/"):
            return help_reply()
        existing = self.finance.replay_prepare(ctx)
        if existing is not None:
            return pending_reply(existing)
        wallets = self.finance.wallet_draft(ctx)
        if wallets:
            return wallet_choice_reply(wallets, ctx.message_id)
        if self.text_provider is None:
            return "Interpretasi teks belum dikonfigurasi. " + HELP
        catalog = {"wallets": self.finance.wallets(ctx), "categories": self.finance.categories(ctx),
                   "jakarta_date": self.finance.clock().astimezone(JAKARTA).date().isoformat()}
        instructions = TEXT_INSTRUCTIONS + EXPENSE_LANGUAGE + "\n" + json.dumps(catalog, ensure_ascii=False)
        decision = self.text_provider.extract(instructions, text)
        intent = decision.get("intent")
        if intent == "prepare":
            data = untrusted_data(decision.get("data"))
            return self.prepare_with_wallet_choice(ctx, data)
        if intent in ("report", "recent"):
            scope = decision.get("wallet_scope")
            month = decision.get("month")
            category = decision.get("category")
            if any(value is not None and not isinstance(value, str) for value in (scope, month, category)):
                raise ProviderError("INVALID_EXTRACTION")
            if intent == "report":
                return report_text(self.finance.report(ctx, scope, month, category))
            return self.recent(ctx, scope)
        return help_reply()

    def recent(self, ctx, scope):
        entries = self.finance.recent(ctx, scope)
        if not entries:
            return "Belum ada transaksi tercatat pada cakupan ini."
        lines = ["🧾 Transaksi terakhir"]
        rows = []
        for number, item in enumerate(entries, start=1):
            lines.extend(("", f"{number}. {transaction_line(item)}",
                          f"{date_text(item['date'])} · {item['category_label'] or 'Transfer internal'}"))
            if item["can_correct"]:
                rows.append([button(f"Koreksi transaksi {number}", "fr:" + compact_uuid(item["id"]))])
        return KeyboardReply("\n".join(lines), rows)
