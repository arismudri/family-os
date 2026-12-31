ALTER TABLE transaction_items ADD COLUMN category_code TEXT REFERENCES categories(code);

CREATE TABLE receipt_wallet_drafts (
    chat_id INTEGER NOT NULL REFERENCES chats(telegram_chat_id),
    message_id INTEGER NOT NULL CHECK (message_id > 0),
    actor_id TEXT NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL,
    payload TEXT,
    PRIMARY KEY (chat_id, message_id)
);
