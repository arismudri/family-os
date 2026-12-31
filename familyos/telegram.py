"""Application entry point for original Telegram messages on private stdin."""

import base64
import binascii
import json
import re
from uuid import uuid4

from .finance import JAKARTA, Context, FinanceError
from .providers import ProviderError
from .receipts import EXPENSE_CATEGORIES, EXPENSE_LANGUAGE, extract_receipt, short_expense

TEXT_INSTRUCTIONS = """Tafsirkan pesan bahasa Indonesia menjadi satu objek JSON.
Untuk pencatatan buat {"intent":"prepare","data":{...}}. Kunci data yang boleh:
type (EXPENSE, INCOME, TRANSFER), wallet, from_wallet, to_wallet, category,
amount (nominal persis dari pesan, boleh teks seperti '75rb'), date (pertahankan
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
HELP = (
    "Misalnya: Beli beras 78rb dari kas bersama. Lalu periksa ringkasan dan gunakan perintah konfirmasi.\n"
    "/catat <JSON>, /dompet, /kategori, /bulanini [kode dompet], /terakhir [kode dompet], "
    "/batal <ID>, /edit <ID pending> <JSON>, /ubah <ID transaksi> <JSON>."
)


def rupiah(value):
    if value is None:
        return "belum terbaca"
    return "Rp" + f"{value:,}".replace(",", ".")


def description(summary):
    wallet = summary["wallet_label"] or f"{summary['from_wallet_label']} → {summary['to_wallet_label']}"
    lines = [
        f"{KINDS[summary['type']]} · {wallet} · {rupiah(summary['amount'])}",
        f"Kategori: {summary['category_label'] or 'Transfer internal'}",
        f"Tanggal: {summary['date']} · Oleh: {summary['actor']}",
    ]
    for key, name in (("merchant", "Toko"), ("note", "Catatan")):
        if summary.get(key):
            lines.append(f"{name}: {summary[key]}")
    for item in summary.get("items", []):
        quantity = " ".join(str(it) for it in (item.get("quantity"), item.get("unit")) if it is not None)
        category = item.get("category")
        category_label = f" · {EXPENSE_CATEGORIES.get(category, category)}" if category else ""
        lines.append(f"• {item['raw_name'] or item['name']} | {quantity or 'jumlah belum terbaca'} | "
                     f"satuan {rupiah(item.get('unit_price'))} | total {rupiah(item.get('total'))}{category_label}")
    receipt = summary.get("receipt")
    if receipt:
        names = {"subtotal": "Subtotal", "discount": "Diskon", "tax": "Pajak",
                 "shipping": "Ongkir", "fees": "Biaya"}
        lines.extend(f"{label}: {rupiah(receipt.get(key))}" for key, label in names.items())
    return "\n".join(lines)


def report_text(report):
    scope = report["wallet_scope"]
    if scope == "FAMILY":
        scope = "Gabungan dompet yang dapat dilihat"
    if report["category"]:
        scope += f" · Kategori {report['category']}"
    return (f"{report['start_date']} s.d. {report['end_date']} · {scope}\n"
            f"Pemasukan: {rupiah(report['income'])}\nPengeluaran: {rupiah(report['expense'])}\n"
            f"Transfer masuk: {rupiah(report['transfers_in'])}\nTransfer keluar: {rupiah(report['transfers_out'])}\n"
            f"Arus bersih: {rupiah(report['net'])}")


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


def pending_text(result, confirm_command):
    if not result["token"]:
        status = result["summary"]["status"]
        states = {"CONFIRMED": "sudah tercatat", "CANCELLED": "sudah dibatalkan"}
        return f"Permintaan ini {states.get(status, 'sudah kedaluwarsa')}.\n" + description(result["summary"])
    warnings = result.get("warnings", [])
    review = "".join(f"\n• {warning}" for warning in warnings)
    return (f"Periksa transaksi pending\n{description(result['summary'])}{review}\n"
            f"Berlaku hingga {result['expiry']}\n{confirm_command} {result['pending_id']} {result['token']}")


def receipt_wallet_text(wallets, photo_message_id, confirm_command):
    command = "/pilihdompet" + confirm_command.removeprefix("/konfirmasi")
    options = "\n".join(f"{wallet['label']}\n{command} {photo_message_id} {wallet['code']}" for wallet in wallets)
    return f"Struk sudah terbaca. Pilih dompet dalam 15 menit untuk lanjut.\n\n{options}"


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
            username = request.get("bot_username", "")
            confirmation = "/konfirmasi"
            if chat_type != "private" and isinstance(username, str) and re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
                confirmation += "@" + username
            text = request.get("text", "")
            if not isinstance(text, str) or len(text) > 4096:
                raise ProviderError("INVALID_EXTRACTION")
            text = text.strip()
            if request.get("photo") is True:
                existing = self.finance.replay_prepare(ctx)
                if existing is not None:
                    return self.result(correlation, pending_text(existing, confirmation))
                wallets = self.finance.receipt_wallet_draft(ctx)
                if wallets:
                    return self.result(correlation, receipt_wallet_text(wallets, message, confirmation))
                if self.vision_provider is None:
                    raise ProviderError("VISION_NOT_CONFIGURED")
                if "image" not in request:
                    return self.result(correlation, "", need_image=True)
                image = base64.b64decode(request["image"], validate=True)
                data = extract_receipt(self.vision_provider, text, image)
                if data["type"] == "EXPENSE" and "wallet" not in data:
                    wallets = self.finance.receipt_wallet_draft(ctx, data)
                    return self.result(correlation, receipt_wallet_text(wallets, message, confirmation))
                return self.result(correlation, pending_text(self.finance.prepare(ctx, data), confirmation))
            return self.result(correlation, self.text(ctx, text, confirmation))
        except FinanceError as error:
            return self.result(correlation, error.user_message, error.code)
        except (ProviderError, binascii.Error, ValueError, TypeError, RecursionError) as error:
            code = str(error) if isinstance(error, ProviderError) else "INVALID_EXTRACTION"
            message = MEDIA_ERRORS.get(code, "Penyedia AI belum dapat membaca permintaan. Gunakan /catat atau coba lagi.")
            if code == "PROVIDER_UNAVAILABLE" and request.get("photo") is True:
                message = "Koneksi ke penyedia vision gagal. Coba kirim ulang foto atau catat lewat pesan teks."
            if isinstance(error, ProviderError) and error.http_status is not None:
                message += f" (HTTP {error.http_status})"
            return self.result(correlation, message, code)

    @staticmethod
    def result(correlation, message, error=None, need_image=False):
        return {"ok": error is None, "data": {"need_image": need_image},
                "error_code": error, "user_message": message, "correlation_id": correlation}

    def text(self, ctx, text, confirmation):
        if not text:
            return HELP
        fields = text.split(maxsplit=1)
        command = fields[0]
        args = fields[1] if len(fields) > 1 else ""
        expense = short_expense(args if command.casefold() == "/catat" else text)
        if expense:
            wallet, category, amount = expense
            if amount is None:
                return "Kirim foto struk dengan caption ini, atau tambahkan nominal dalam pesan teks."
            data = {"type": "EXPENSE", "wallet": wallet, "category": category, "amount": amount}
            return pending_text(self.finance.prepare(ctx, data), confirmation)
        if command == "/konfirmasi":
            tokens = args.split()
            if len(tokens) != 2:
                return "Gunakan /konfirmasi <ID pending> <token> dari ringkasan."
            return "Transaksi tercatat\n" + description(self.finance.confirm(ctx, *tokens))
        if command == "/batal":
            self.finance.cancel(ctx, args)
            return "Transaksi pending dibatalkan."
        if command in {"/ubah", "/edit"}:
            pending, _, raw = args.partition(" ")
            edit = self.finance.prepare_correction if command == "/ubah" else self.finance.edit_pending
            return pending_text(edit(ctx, pending, edit_data(raw)), confirmation)
        if command == "/catat":
            return pending_text(self.finance.prepare(ctx, untrusted_data(json.loads(args))), confirmation)
        if command == "/pilihdompet":
            photo_message, _, wallet = args.partition(" ")
            if not re.fullmatch(r"[0-9]{1,19}", photo_message) or not wallet.strip():
                return "Gunakan perintah /pilihdompet dari balasan untuk foto struk."
            result = self.finance.select_receipt_wallet(ctx, int(photo_message), wallet)
            return pending_text(result, confirmation)
        if command == "/dompet":
            return json.dumps(self.finance.wallets(ctx), ensure_ascii=False)
        if command == "/kategori":
            return json.dumps(self.finance.categories(ctx), ensure_ascii=False)
        if command == "/bulanini":
            return report_text(self.finance.report(ctx, args or None))
        if command == "/terakhir":
            return self.recent(ctx, args or None)
        if command.startswith("/"):
            return HELP
        existing = self.finance.replay_prepare(ctx)
        if existing is not None:
            return pending_text(existing, confirmation)
        if self.text_provider is None:
            return "Interpretasi teks belum dikonfigurasi. " + HELP
        catalog = {"wallets": self.finance.wallets(ctx), "categories": self.finance.categories(ctx),
                   "jakarta_date": self.finance.clock().astimezone(JAKARTA).date().isoformat()}
        instructions = TEXT_INSTRUCTIONS + EXPENSE_LANGUAGE + "\n" + json.dumps(catalog, ensure_ascii=False)
        decision = self.text_provider.extract(instructions, text)
        intent = decision.get("intent")
        if intent == "prepare":
            data = untrusted_data(decision.get("data"))
            return pending_text(self.finance.prepare(ctx, data), confirmation)
        if intent in ("report", "recent"):
            scope = decision.get("wallet_scope")
            month = decision.get("month")
            category = decision.get("category")
            if any(value is not None and not isinstance(value, str) for value in (scope, month, category)):
                raise ProviderError("INVALID_EXTRACTION")
            if intent == "report":
                return report_text(self.finance.report(ctx, scope, month, category))
            return self.recent(ctx, scope)
        return HELP

    def recent(self, ctx, scope):
        entries = self.finance.recent(ctx, scope)
        if not entries:
            return "Belum ada transaksi tercatat pada cakupan ini."
        return "\n".join(f"{item['id']} · {item['date']} · {KINDS[item['type']]} · "
                         f"{item['wallet_label'] or item['from_wallet_label'] + ' → ' + item['to_wallet_label']} · "
                         f"{rupiah(item['amount'])}" for item in entries)
