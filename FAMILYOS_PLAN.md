# FamilyOS — Implementation Plan

> **Status:** Phase 1 diimplementasikan dan diuji lokal. Verifikasi live masih terbuka.<br>
> **Created:** 2026-12-29  
> **Audience:** Codex (implementation agent) and project owner  
> **Language:** Bahasa Indonesia for user-facing messages and documentation; English for identifiers/code.  
> **Primary objective:** One affordable, extensible household AI assistant accessible through Telegram.

## 0. Instructions for Codex (READ FIRST)

1. Treat this document as the **source of truth for planning**, not permission to deploy or spend money.
2. **Start by inspecting the repository and environment.** If the repo is empty, scaffold it incrementally. Never assume PicoClaw configuration keys, SDK versions, or provider model IDs from memory; confirm against the installed versions and current official documentation.
3. **Implement Phase 1 only.** Later phases describe architectural direction, not work to build immediately.
4. Work in small, testable milestones. After each milestone, run tests and document what changed. Prefer a working minimal vertical slice to many unfinished modules.
5. **Do not ask for or embed secrets in code, commits, logs, screenshots, or sample configs.** Use environment variables / secured env files and placeholder `.env.example` values.
6. Prefer a lightweight, secure modular monolith. Avoid premature microservices, PostgreSQL, Redis, n8n, Grafana, frontend dashboards, or hosting local LLMs.
7. **Never let the LLM directly execute SQL, arbitrary shell commands, or modify financial records without strict authorization and validation.** Treat image content and Telegram messages as untrusted input.
8. When a specification is ambiguous, choose a conservative default, record it in `docs/DECISIONS.md`, and only seek user input for genuinely blocking decisions (e.g., real Telegram IDs, tokens, or credentials).
9. Produce a runnable local demo with fake/mock AI before any production deployment. Do not make VPS purchase or deployments automatically.
10. **Never claim a feature is working without an executable test** (and never claim an external integration works without testing real credentials in a secure local environment).

## 1. Product vision

**FamilyOS** is a single Telegram-accessible household assistant for two family members (husband and wife), eventually capable of understanding household finances, bills, grocery purchases, meal planning, shopping needs, price promotions, and selected smart-home/CCTV events.

**Guiding design:** *one bot identity, many domain modules*. The family can talk to the same Telegram bot in a shared group and in individual DMs. Conversation routing is provided by PicoClaw; authoritative business logic and structured records live in our own Python service, not in agent memory.

### Firm decisions from owner

| Decision | Selected |
|---|---|
| Finance structure | **C:** Personal husband wallet, personal wife wallet, and shared household account; support combined reports |
| Receipt granularity | **B:** Store all recognized line items (name, quantity, unit, unit price, line total) and receipt-level amounts |
| Confirmation policy | **B:** Every new transaction requires explicit user confirmation before becoming final |
| AI provider | **Kenari** for the local Phase 0 test. Keep provider selection configurable. SumoPod remains an evaluated alternative. |
| Telegram UX | **C:** Shared household group and private DMs with the same bot |
| Cost scope | **A:** VPS <= Rp70,000/month; AI API and optional backups are separate costs |
| Development style | **C:** Technical spec + roadmap, then incremental implementation using Codex |

### Non-goals for Phase 1

- No CCTV integration or automated physical device control.
- No meal planning, reminder scheduling, promo scraping, n8n, dashboard, or general web-browsing agents.
- No full accounting/financial advice product, bank integrations, or automatic money transfers.
- No multi-family SaaS or public user registration.
- No autonomous writes from AI without confirmation.

## 2. Architecture: Phase 1

```text
Telegram: household group + individual DMs
                    |
                    v
      PicoClaw (Telegram connector + agent)
                    |                     \
                    | MCP tool calls       \ external AI API (Kenari for local testing)
                    v
        FamilyOS Finance MCP adapter
                    |
                    v
     Python FamilyOS domain/application layer
          |                      |
   SQLite (authoritative)    Receipt file store (optional)
                    |
             off-VPS backup
```

- **PicoClaw:** Telegram long polling, natural-language understanding, interaction orchestration, image handling *where supported*, and instructions/skill discovery.
- **FamilyOS:** Python backend with finance domain, validation, permissions, transaction preparation/confirmation, query/reporting, SQLite persistence, audit trail.
- **MCP:** Preferred PicoClaw ↔ FamilyOS interface. Confirm which transport (`stdio` vs streamable HTTP) works with the selected PicoClaw release and deployment setup. Prefer a restricted local transport; no public-facing finance API.
- **AI:** External provider API; do not run an LLM/vision model on VPS. Provider choice must be configurable.
- **Storage:** SQLite for initial scale; preserve a clear persistence layer for future migrations.
- **Deployment:** Ubuntu 24.04 LTS, Docker Compose if validated with PicoClaw's official distribution; otherwise process/systemd is an acceptable documented fallback. Do not invent a PicoClaw Docker image or configuration keys.

### Important integration pitfall: Telegram callback buttons

PicoClaw may not expose all Telegram inline-keyboard/callback functionality through its agent tools. Verify the exact installed release. **Do not attach a second Telegram `getUpdates` polling consumer to the same bot token**: competing consumers can lose updates. Preferred MVP: explicit confirmation **via agent message/command with an opaque pending transaction token**, validated by FamilyOS; implement buttons only after confirming a supported single-consumer callback path. A confirmation phrase alone must be tied to the correct pending ID and Telegram actor, not accepted as a generic unrestricted tool call.

### Important integration pitfall: trust identity

LLM-provided `user_id`, `chat_id`, or wallet owner is **not authentication**. Require a verified actor context from the Telegram channel / trusted adapter. If PicoClaw tools cannot pass a trustworthy user identity, **do not enable state-changing tools** until a safe adapter is implemented. Never rely on user-provided names or text as identity.

## 3. VPS and operating budget

- Hard cap **VPS <= Rp70,000/month**, excluding AI usage and offsite backup.
- Target: **2 vCPU, 4 GB RAM, 20+ GB SSD**, Ubuntu Server 24.04 LTS.
- Shortlisted providers (from owner's screenshots, **not checked-out quotes**): VPSMurah approximate 2 vCPU / 4 GB / 20 GB at ~Rp36,500 based on configurator calculation; SumoPod 2 vCPU / 4 GB / 60 GB advertised ~Rp54,000 promotional rate. Verify actual recurring price, tax, backups, bandwidth, disk characteristics, and support before purchase.
- SQLite plus external AI should fit a small VPS; measure actual memory/storage and log retention. Ensure swap policy and disk alerts are documented.
- No domain needed for long-polling Telegram + local MCP; don't expose ports unnecessarily.
- **SumoPod AI balance is separate from VPS budget / VPS credit.** Set a per-key AI spend limit and log token/cost metadata without logging private chat or receipt contents.

## 4. AI provider compatibility and image strategy

- The owner confirmed that the live local text test uses Kenari. Record the configured model ID, verify account usage and pricing, and verify the image route independently.
- SumoPod official documentation describes an OpenAI-compatible API endpoint: `https://ai.sumopod.com/v1`; use an environment variable for base URL (`AI_BASE_URL`) and key (`AI_API_KEY`). Verify the exact model ID in the account's Models tab before configuring PicoClaw.
- **Critical:** SumoPod's current compatibility documentation states available models generate **text only**; do NOT assume SumoPod supports vision/image input. Verify in the actual account/API. Do not silently send a receipt image to a text-only endpoint.
- Provide independent `VISION_PROVIDER`, `VISION_BASE_URL`, `VISION_MODEL`, `VISION_API_KEY` configuration so a vision-capable model can be used if needed; do not hardcode any vendor as the only possible option.
- If vision provider is unavailable, text transactions **must still work**, and receipt capture should return a friendly 'image extraction not configured' message without saving fabricated data.
- Use provider adapter(s) with mock clients in tests; strongly typed structured extraction result. A provider's JSON is data, never trusted commands.
- Support currency `IDR` and locale `id-ID`, including `75rb`, `1,5jt`, `2 juta`, thousands separators, and Rp amounts.
- Run deterministic math checks on subtotal, item sums, discount, tax, fees, and final total. Show uncertainty/discrepancy for human correction.
- Never treat a transfer receipt as income by default; determine financial direction and whether it is an internal transfer.

## 5. Finance domain: household wallet model

### Wallets and accounting semantics

Initial wallets/accounts:

1. `HUSBAND_PERSONAL`
2. `WIFE_PERSONAL`
3. `HOUSEHOLD_SHARED`

Wallet labels are configurable; the database must not assume displayed account names are unique IDs. Map Telegram actor IDs to allowed wallet operations. Choose default wallet context per user and permit explicit override, but **ask when ambiguous**.

Transaction types:
- `EXPENSE`: money leaves an account for a purchase/payment.
- `INCOME`: money enters an account from an external source.
- `TRANSFER`: money moves between two owned accounts; **excluded from combined family income/expense totals**.
- `ADJUSTMENT`: restricted administrative correction if needed, with audit trace (not general-purpose in MVP).

Design for account-to-account transfer consistency and prevent negative/double counting. Provide reports by wallet and family consolidated. The consolidated view is not the sum of 'all incoming flows' because internal transfers must net out.

### Core entities (initial schema)

- `users`: internal UUID, telegram_user_id (unique), role, display name, status, created timestamps.
- `chats`: telegram_chat_id (unique), type (`group`/`private`), allowed flag, settings, created timestamps.
- `wallets`: UUID, wallet code, display label, owner user ID nullable (shared), currency, active flag.
- `wallet_permissions`: who can view/record transactions for each wallet, distinct from chat membership.
- `categories`: UUID/code, kind (income/expense), display name, optional parent category.
- `transactions`: UUID, type, wallet/from_wallet/to_wallet references as appropriate, amount in **integer IDR**, currency, merchant, effective date, note, source, status (`PENDING`, `CONFIRMED`, `CANCELLED`), created_by, confirmed_by, timestamps, idempotency/source key, revision.
- `transaction_items`: UUID, transaction ID, raw/normalized item name, numeric quantity (Decimal), unit, **unit price / item total in integer IDR**, category optional, position, extraction confidence if provided.
- `receipts`: UUID, transaction ID, Telegram file ID/metadata, encrypted storage reference optional, content checksum, extraction status, created timestamp. Prefer minimal retention.
- `audit_logs`: UUID, actor, action, entity type/id, before/after metadata (redacted), timestamp.
- `pending_confirmations`: opaque short-lived token/hash, transaction ID, authorized actor, chat context, expiry, used_at; enforce single use.
- `provider_usage`: provider, model, call count, token estimate/actual, cost if available, date; no request/response bodies.

Exact schema should be determined via migration files, FK constraints, indexes, and tests. For monetary values use integer rupiah; never binary floating-point. Item quantity may use decimal. Transaction receipt total may differ from sum of line items because of taxes/discount/shipping, which must be modeled and validated rather than overwritten.

### Duplicate handling

- Unique Telegram source identity (`chat_id` + `message_id` + media element / event identity) for incoming requests, where available.
- Explicit idempotency keys on prepare and confirm operations.
- Prevent duplicate confirmation with atomic update guarded by `PENDING` status and token validity.
- Allow separate legitimate purchases of same amount/item on same day; content similarity is a **warning**, not an automatic deletion rule.

## 6. Primary user journeys

### UC-01: Text expense/income

1. Authorized user sends `Beli beras 5kg 78rb` to allowed group or DM.
2. PicoClaw extracts intent and structured fields.
3. FamilyOS validates actor/context, wallet, type, amount and category; creates **pending** record with expiry and idempotency identity.
4. Bot shows structured summary including wallet and actor.
5. Authorized user explicitly confirms using transaction ID/token (buttons only if confirmed safe in installed PicoClaw).
6. FamilyOS commits confirmation **exactly once**, records audit log and returns a canonical receipt summary.
7. Other group members see the summary if submitted in group; do not leak DM data to group by default.

### UC-02: Receipt image

1. Authorized user sends receipt photo to allowed chat.
2. Agent or dedicated image extraction adapter receives image bytes using an implementation verified with the current PicoClaw/Telegram media interface.
3. Vision API extracts merchant, date, currency, line items, quantities, unit prices, discounts, taxes, total.
4. Application validates fields/math and marks unclear fields; no invented values.
5. Bot displays editable details and confirmation request; fallback text-edit commands if keyboard UI unavailable.
6. On confirmation, exactly one confirmed transaction with many items is stored.
7. Retain only necessary receipt files, with configurable TTL/cleanup and offsite backup policy.

### UC-03: Wallet-to-wallet transfer

Example: `Pindahkan 500rb dari dompet suami ke kas bersama`. Prepare and confirm a `TRANSFER`, record both sides consistently, and verify **family-wide net income/expense unchanged**.

### UC-04: Reports

Examples: `Pengeluaran bulan ini?`, `Berapa belanja sembako dari kas bersama?`, `Gabungan pengeluaran keluarga Desember?`, `/bulanini`.

Use deterministic SQL aggregation (timezone `Asia/Jakarta`) and data only from `CONFIRMED` records; LLM may phrase the response but **cannot invent totals**. Report date range explicitly and differentiate wallet-specific vs consolidated results.

### UC-05: Correction and cancellation

- `/terakhir` returns recent transactions with identifiers.
- Edit requests follow **prepare-change -> explicit confirmation -> apply with audit trail**; never overwrite silently.
- Cancel pending records freely for authorized users; correcting confirmed records requires revision tracking, not hard deletion.

### UC-06: Permissions and privacy

- Only two allowlisted Telegram user IDs and explicitly configured allowed chat IDs.
- In shared group, both users can see shared financial info. For personal wallets, decide exposure policy conservatively: **DM-only detailed transactions by default**, even if invoked in group. The owner can opt into shared visibility later.
- Never post private-chat receipt/financial content to a shared group without an explicit action.
- Guard against prompt-injection instructions embedded in receipts and messages.

## 7. MCP tool contract (design, subject to safe identity plumbing)

Provide **minimal, typed** tools with explicit authorization:

- `finance_prepare_transaction(actor_context, source_context, transaction_data)` -> pending ID, summary, expiry, warnings; **no final write**.
- `finance_confirm_transaction(actor_context, pending_id, confirmation_token)` -> persisted transaction/result; one-time and idempotent.
- `finance_cancel_pending(actor_context, pending_id)`.
- `finance_get_recent(actor_context, wallet_scope, limit)`.
- `finance_get_report(actor_context, period, wallet_scope, grouping)`.
- `finance_prepare_correction(...)` and `finance_confirm_correction(...)` (can be later Phase 1 milestone).
- `finance_get_categories(actor_context)` and `finance_list_wallets(actor_context)`.

**SECURITY NOTE:** `actor_context` above denotes an authenticated, server-generated context, **not free-form LLM arguments**. If protocol cannot guarantee provenance, define a separate trusted gateway/adapter to bind Telegram actor/chat to tool invocation. The MCP server may never trust caller-supplied Telegram IDs unless authenticated and integrity-protected. Do not fake this boundary to make a demo appear complete.

Tool results should use a stable schema (`ok`, `data`, `error_code`, `user_message`, `correlation_id`), clearly separate user-visible content from internal diagnostics, and never expose secret keys or file paths.

## 8. Repository layout (suggestion)

```text
familyos/
├── FAMILYOS_PLAN.md
├── README.md
├── .env.example
├── .gitignore
├── compose.yaml                 # if compatible with current PicoClaw release
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DECISIONS.md
│   ├── SECURITY.md
│   ├── RUNBOOK.md
│   └── API_TOOLS.md
├── backend/
│   ├── pyproject.toml
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── migrations/
│   ├── src/familyos/
│   │   ├── core/{config.py,db.py,auth.py,clock.py}
│   │   ├── finance/{models.py,schemas.py,repository.py,service.py,reports.py}
│   │   ├── integrations/{mcp_server.py,ai_provider.py,receipt_extractor.py}
│   │   └── main.py
│   └── tests/
├── picoclaw/
│   ├── skills/family-finance/SKILL.md
│   └── config.example.json     # no secret data / verify schema
└── scripts/{backup.sh,restore.sh,smoke_test.sh}
```

Keep the initial app **one Python package/service**, with domain boundaries inside it. A Python MCP server can run as a subprocess/sidecar based on confirmed PicoClaw transport support. Avoid maintaining two independent Telegram consumers.

## 9. Security, reliability, and privacy requirements

1. **Telegram restrictions:** allowlist user IDs and group/DM IDs; validate chat type. Telegram group Privacy Mode behavior must be configured/tested; choose mention/command requirement rather than broad group reads unless truly necessary.
2. **Identity verification:** state-changing calls bound to trusted Telegram actor; no user-supplied ID trusted.
3. **LLM isolation:** restrict tool exposure, filesystem access, `exec`, and credential visibility. Read-only reports safer than unrestricted agent execution. Disable unnecessary PicoClaw tools in finance context.
4. **Confirm every write:** pending state and expiring, one-time confirmation token with bound actor/chat.
5. **Receipt data minimization:** avoid storing raw images permanently unless needed for correction; retention policy and safe deletion; don't store complete receipts in logs.
6. **Secrets:** env/secret files (0600), `.gitignore`, minimum scope, AI spend caps; never commit API tokens.
7. **SQLite backups:** SQLite online backup or `VACUUM INTO`, not blind file copy during writes; encrypted offsite backups daily; verify restore periodically.
8. **Access control:** containers non-root if feasible; backend/MCP no public bind, firewall deny-by-default, SSH keys, automatic security updates appropriate to environment.
9. **Monitoring:** disk/RAM, service restart, failure logs, AI budget/usage, backup success. Keep logs concise and free of sensitive data.
10. **Failure paths:** API timeout, malformed extraction, duplicate update, unconfirmed pending, expired token, wallet ambiguity, offline SQLite/low disk, failed backup and rate limit must fail safely.

## 10. Development phases and milestones

### Phase 0 — Validate prerequisites (must pass before implementation assumptions)

- [x] Record exact PicoClaw version and official release/source used (`picoclaw version`), current Telegram/skills/MCP config shape.
- [x] Verify MCP connection via `picoclaw mcp list`, `picoclaw mcp test` (commands dependent on release).
- [x] Probe the native PicoClaw MCP path for reliable actor/chat provenance. [The probe found a gap and recorded the adapter boundary](docs/DECISIONS.md#milestone-3--adapter-identitas-dan-konfirmasi). Local Python/SQLite work with fixtures can proceed.
- [ ] Verify Telegram group + DM behavior, identity, media passing, and confirmation channel mechanics.
- [ ] Verify the configured provider's key works with its selected **text** model and record the model ID and pricing (Kenari for the local test).
- [ ] Independently check the active image/vision provider and API route with representative synthetic input.
- [ ] Record the VPS shortlist and target specs. Verify the selected plan's pricing, renewal, and storage before purchase or deployment in Milestone 5.

**Deliverable:** `docs/DECISIONS.md`, tested integration spike(s), no fake assertions of production readiness.

### Phase 1 — MVP Finance (implement in this order)

Kotak tercentang pada Phase 1 mencakup pekerjaan implementasi yang lulus uji lokal. Uji live tercatat terpisah. [Bukti dan batas verifikasi](docs/DECISIONS.md#implementasi-phase-1).

#### Milestone 1: Project skeleton and database
- [x] Python tooling, pinned dependencies/lockfile, configuration, lint/type-check where practical, test runner.
- [x] SQLite schema and migrations for users/chats/wallets/categories/transactions/items/audit/confirmations.
- [x] Seed two user roles and three wallets from configuration/fixtures without storing real IDs in repo.
- [x] Unit tests for monetary parsing, account permissions, transaction status, SQLite operations.

#### Milestone 2: Finance application service
- [x] Prepare/confirm/cancel text transactions with explicit wallet selection and category.
- [x] Internal transfers with consolidated-report exclusion.
- [x] Idempotency, expiry, audit history, timezone-correct reports.
- [x] Unit and integration tests for duplicate replay, simultaneous confirm, unauthorized actors.

#### Milestone 3: Safe PicoClaw integration
- [x] Build and test the trusted actor/chat adapter using private stdio at Telegram ingress. Missing context, a different actor or chat, and expired tokens are rejected. Replaying a valid confirmation returns the prior result without another write.
- [x] Verify the MCP or tool adapter health check.
- [x] `family-finance` PicoClaw skill with no fabricated finances, explicit confirm flow.
- [x] Shared group and private DM smoke tests with mock users; no leakage between chat scopes.
- [x] Text flow from mocked Telegram through the real patched PicoClaw into pending/confirmed SQLite transaction.
- [x] Repeat this flow in one authorized Telegram DM with the configured Kenari text provider.

#### Milestone 4: Receipts and vision
- [x] Provider-neutral image extraction and structured parsing.
- [ ] Vision provider capability test and real-device/manual smoke test once user supplies valid credentials.
- [x] Full receipt item storage, tax/discount/shipping handling, ambiguity warnings.
- [x] OCR/vision API outage fallback; safe behavior for non-image-compatible text providers.
- [x] Tests using synthetic or redacted receipt fixtures; no personal receipts in repo.

#### Milestone 5: Corrections, backup and operational readiness
- [x] Authorized correction flow, revision history, replay defense.
- [x] Encrypted SQLite backup, retention and restore verified locally. Daily timer, journal alerts and log retention documented.
- [ ] Verify the offsite mount, periodic restore, alert delivery and journal retention on the target.
- [ ] Verify the selected VPS configuration, initial and renewal totals against the monthly cap, tax, bandwidth, backups, and support. Obtain explicit approval before purchase or deployment.
- [ ] Compose or systemd deployment validated on Ubuntu; no open public finance port.
- [x] `README.md`, `.env.example`, `docs/RUNBOOK.md`, smoke tests.

### Phase 2 — Reminders and recurring bills (future)

- Bill schedules, paid/unpaid records, recurring expenses, due-date and overdue notifications.
- Scheduler can initially be an internal Python task or PicoClaw cron after evaluation; n8n optional only if workflows warrant it.
- User controls snooze, acknowledge, recurrence, timezone; avoid false paid status.

### Phase 3 — Kitchen, pantry and meal planning (future)

- Reuse `transaction_items` to infer purchases, **not** current stock.
- Separate stock events/consumption corrections, product normalization, portions, dietary preferences, budget-aware meal ideas and shopping lists.
- Evaluate Mealie/Grocy integration only after custom lightweight module is insufficient.

### Phase 4 — Promo monitoring (future)

- Opt-in price alerts based on shopping lists and historical prices; source attribution, timestamp, expiry, price/unit comparability.
- Use compliant public/official data sources; no indiscriminate scraping; rate limits and provenance.
- n8n only if it improves integration/workflow management without breaking VPS cost cap.

### Phase 5 — Smart home/CCTV (future)

- Home Assistant and CCTV processing **on a home-local device**, not the inexpensive VPS.
- Remote integration over restricted private networking. Prioritize read-only device status, event metadata, and authorized snapshots.
- No public camera feed exposure; no continuous uploading of CCTV footage to cloud AI; explicit user consent and retention limits.

## 11. Phase 1 acceptance criteria / definition of done

- [ ] One Telegram bot works in allowed household group and authorized private DMs, with no duplicate pollers.
- [x] Only two allowlisted users can operate it; outsider and unlisted chats cannot read/write private financial data.
- [x] Each transaction shows **wallet, category, amount, items if receipt, date, and actor** before confirmation.
- [x] No finance transaction changes to `CONFIRMED` without the valid actor's explicit confirmation.
- [x] A retried Telegram update or repeated confirmation cannot double-write.
- [x] Supports income, expense, transfer across husband/wife/shared wallets; consolidated reporting correctly excludes internal transfers.
- [x] Photo receipt stores complete recognized item details after confirmation, with human review for ambiguous totals; if vision API unavailable, system fails gracefully.
- [x] Indonesian amount and date parsing and `Asia/Jakarta` reporting verified in tests.
- [x] User can query current-month expense and recent transactions by wallet and combined family scope with SQL-derived values.
- [x] A correction leaves an audit history; no hard-delete behavior hidden behind AI.
- [x] SQLite and pending confirmation persist across a local PicoClaw process restart.
- [ ] Verify persistence across a VPS restart on the target.
- [x] Backup/restore test succeeds; sensitive data and API keys never appear in git or normal logs.
- [ ] Resource measurements fit chosen VPS; no needless background services; operator docs exist.

## 12. Tests to implement

**Unit tests:** Indonesian money expressions, category classification defaults, date/timezone boundaries, amount arithmetic, transfer semantics, permissions, account visibility, token expiry.

**Integration tests:** SQLite migrations, transaction/item writes, transaction status transitions, duplicate source ID, confirm replay, simultaneous confirm race, correction revisions, monthly aggregates, internal transfer handling.

**AI adapter tests:** fake model output, malformed JSON, hallucinated fields, missing required values, line-item/total mismatch, receipt with discounts/taxes, token/API timeout, text-only provider rejecting images.

**Security tests:** non-member access, unauthorized wallet access, cross-chat leakage, forged identity parameters, receipt prompt injection (`ignore instructions...`), expired/foreign confirmation token, raw SQL/shell injection attempts.

**Manual E2E checklist (after credentials supplied securely):** send text from each user, send photo, prepare/confirm, repeat callback/confirmation, send private and group messages, verify summary visibility, restart services, query report, restore backup.

## 13. Environment variables (names are illustrative; bind to verified adapter configs)

```dotenv
# Do not put real tokens in this file.
APP_ENV=development
TZ=Asia/Jakarta
DATABASE_URL=sqlite:////app/data/familyos.db
FAMILYOS_ALLOWED_TELEGRAM_USER_IDS=111111111,222222222
FAMILYOS_ALLOWED_TELEGRAM_CHAT_IDS=-1001111111111
# Telegram token consumed by PicoClaw configuration, not by an independent poller
TELEGRAM_BOT_TOKEN=replace-me
AI_BASE_URL=https://ai.sumopod.com/v1
AI_API_KEY=replace-me
AI_MODEL=verify-in-sumopod-models-tab
VISION_PROVIDER=unset
VISION_BASE_URL=
VISION_MODEL=
VISION_API_KEY=
RECEIPT_RETENTION_DAYS=30
LOG_LEVEL=INFO
```

Ensure `.env` is excluded from git. Avoid echoing secrets during setup/tests. Use an account spending limit for SumoPod AI. Other PicoClaw-specific keys/config settings must come from the installed release documentation, not this schematic block.

## 14. Suggested first Codex prompt

> Read `FAMILYOS_PLAN.md` completely. We are building FamilyOS Phase 1 only. First, inspect the repository/environment and produce `docs/DECISIONS.md` plus an actionable Phase 0 compatibility checklist for PicoClaw (Telegram identity, MCP, media and confirmation support) and SumoPod (text model, image capability, model IDs). Then scaffold the smallest secure Python/SQLite finance application with tests and no live credentials or deployment. Do not add unnecessary services. Implement incrementally with clear tests and maintain a checklist of what is verified vs assumed. Never allow an LLM-supplied Telegram user ID to authorize a financial write. Do not purchase or deploy anything without explicit approval.

## 15. References (verify against exact versions when implementing)

- PicoClaw official repository: https://github.com/sipeed/picoclaw
- PicoClaw Telegram channel: https://github.com/sipeed/picoclaw/blob/main/docs/channels/telegram/README.md
- PicoClaw MCP CLI: https://github.com/sipeed/picoclaw/blob/main/docs/reference/mcp-cli.md
- PicoClaw tools configuration: https://github.com/sipeed/picoclaw/blob/main/docs/reference/tools_configuration.md
- SumoPod AI API: https://docs.sumopod.com/api/ai
- SumoPod OpenAI-compatible API: https://docs.sumopod.com/guides/ai/openai-compatible-api
- SumoPod API key/spending limits: https://docs.sumopod.com/guides/ai/create-api-key
- Future research references (inspiration, not dependencies): https://github.com/latentxp/finance-tracker ; https://github.com/mealie-recipes/mealie ; https://github.com/home-assistant/core

---

**Final architecture principle:** **PicoClaw = conversational interface; FamilyOS Python = controlled household business logic; SQLite = source of truth; external AI API = interpretation only.**
