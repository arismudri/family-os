CREATE TABLE users (
    id TEXT PRIMARY KEY NOT NULL,
    telegram_user_id INTEGER NOT NULL UNIQUE CHECK (telegram_user_id > 0),
    role TEXT NOT NULL UNIQUE CHECK (role IN ('HUSBAND', 'WIFE')),
    display_name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE chats (
    telegram_chat_id INTEGER PRIMARY KEY,
    type TEXT NOT NULL CHECK (type IN ('private', 'group')),
    owner_user_id TEXT REFERENCES users(id),
    allowed INTEGER NOT NULL DEFAULT 1 CHECK (allowed IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (type = 'private' AND telegram_chat_id > 0 AND owner_user_id IS NOT NULL) OR
        (type = 'group' AND telegram_chat_id < 0 AND owner_user_id IS NULL)
    )
);

CREATE TABLE wallets (
    id TEXT PRIMARY KEY NOT NULL,
    code TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL,
    owner_user_id TEXT REFERENCES users(id),
    currency TEXT NOT NULL DEFAULT 'IDR' CHECK (currency = 'IDR'),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);

CREATE TABLE wallet_permissions (
    user_id TEXT NOT NULL REFERENCES users(id),
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    can_view INTEGER NOT NULL CHECK (can_view IN (0, 1)),
    can_record INTEGER NOT NULL CHECK (can_record IN (0, 1)),
    PRIMARY KEY (user_id, wallet_id)
);

CREATE TABLE categories (
    code TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('EXPENSE', 'INCOME')),
    label TEXT NOT NULL,
    parent_code TEXT REFERENCES categories(code)
);

CREATE TABLE transactions (
    id TEXT PRIMARY KEY NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('EXPENSE', 'INCOME', 'TRANSFER')),
    wallet_id TEXT REFERENCES wallets(id),
    from_wallet_id TEXT REFERENCES wallets(id),
    to_wallet_id TEXT REFERENCES wallets(id),
    amount INTEGER NOT NULL CHECK (typeof(amount) = 'integer' AND amount > 0),
    currency TEXT NOT NULL DEFAULT 'IDR' CHECK (currency = 'IDR'),
    category_code TEXT REFERENCES categories(code),
    merchant TEXT,
    effective_date TEXT NOT NULL,
    note TEXT,
    source TEXT NOT NULL CHECK (source IN ('TEXT', 'RECEIPT')),
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'CONFIRMED', 'CANCELLED')),
    created_by TEXT NOT NULL REFERENCES users(id),
    confirmed_by TEXT REFERENCES users(id),
    chat_id INTEGER NOT NULL REFERENCES chats(telegram_chat_id),
    message_id INTEGER NOT NULL CHECK (message_id > 0),
    created_at TEXT NOT NULL,
    confirmed_at TEXT,
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    correction_of TEXT REFERENCES transactions(id),
    request_kind TEXT NOT NULL CHECK (request_kind IN ('PREPARE', 'CORRECT', 'EDIT')),
    request_target TEXT REFERENCES transactions(id),
    superseded_by TEXT UNIQUE REFERENCES transactions(id),
    UNIQUE (chat_id, message_id),
    CHECK (
        (type IN ('EXPENSE', 'INCOME') AND wallet_id IS NOT NULL AND
            category_code IS NOT NULL AND from_wallet_id IS NULL AND to_wallet_id IS NULL) OR
        (type = 'TRANSFER' AND wallet_id IS NULL AND category_code IS NULL AND
            from_wallet_id IS NOT NULL AND to_wallet_id IS NOT NULL AND from_wallet_id <> to_wallet_id)
    ),
    CHECK (
        (status = 'CONFIRMED' AND confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL) OR
        (status <> 'CONFIRMED' AND confirmed_by IS NULL AND confirmed_at IS NULL)
    )
);

CREATE INDEX transactions_report_date ON transactions (effective_date)
    WHERE status = 'CONFIRMED' AND superseded_by IS NULL;
CREATE INDEX transactions_scope ON transactions (chat_id, created_by, effective_date);

CREATE TABLE transaction_items (
    id TEXT PRIMARY KEY NOT NULL,
    transaction_id TEXT NOT NULL REFERENCES transactions(id),
    position INTEGER NOT NULL CHECK (position >= 0),
    raw_name TEXT,
    name TEXT,
    quantity TEXT,
    unit TEXT,
    unit_price INTEGER CHECK (unit_price IS NULL OR (typeof(unit_price) = 'integer' AND unit_price >= 0)),
    total INTEGER CHECK (total IS NULL OR (typeof(total) = 'integer' AND total >= 0)),
    confidence TEXT,
    UNIQUE (transaction_id, position)
);

CREATE TABLE receipts (
    id TEXT PRIMARY KEY NOT NULL,
    transaction_id TEXT NOT NULL UNIQUE REFERENCES transactions(id),
    telegram_file_id TEXT,
    checksum TEXT,
    extraction_status TEXT NOT NULL,
    subtotal INTEGER CHECK (subtotal IS NULL OR (typeof(subtotal) = 'integer' AND subtotal >= 0)),
    discount INTEGER CHECK (discount IS NULL OR (typeof(discount) = 'integer' AND discount >= 0)),
    tax INTEGER CHECK (tax IS NULL OR (typeof(tax) = 'integer' AND tax >= 0)),
    shipping INTEGER CHECK (shipping IS NULL OR (typeof(shipping) = 'integer' AND shipping >= 0)),
    fees INTEGER CHECK (fees IS NULL OR (typeof(fees) = 'integer' AND fees >= 0)),
    created_at TEXT NOT NULL
);

CREATE TABLE pending_confirmations (
    transaction_id TEXT PRIMARY KEY NOT NULL REFERENCES transactions(id),
    actor_id TEXT NOT NULL REFERENCES users(id),
    chat_id INTEGER NOT NULL REFERENCES chats(telegram_chat_id),
    token_hash BLOB NOT NULL UNIQUE,
    token TEXT,
    expires_at TEXT NOT NULL,
    used_at TEXT
);

CREATE INDEX pending_confirmations_live_expiry ON pending_confirmations (expires_at)
    WHERE token IS NOT NULL;

CREATE TABLE audit_logs (
    id TEXT PRIMARY KEY NOT NULL,
    actor_id TEXT NOT NULL REFERENCES users(id),
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT 'TRANSACTION',
    entity_id TEXT NOT NULL REFERENCES transactions(id),
    before_metadata TEXT,
    after_metadata TEXT,
    timestamp TEXT NOT NULL
);

CREATE TABLE provider_usage (
    id TEXT PRIMARY KEY NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    usage_date TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 1 CHECK (calls > 0),
    input_tokens INTEGER CHECK (input_tokens >= 0),
    output_tokens INTEGER CHECK (output_tokens >= 0),
    cost TEXT
);
