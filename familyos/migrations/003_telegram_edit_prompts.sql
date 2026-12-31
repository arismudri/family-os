CREATE TABLE telegram_edit_prompts (
    reference TEXT PRIMARY KEY NOT NULL,
    transaction_id TEXT NOT NULL REFERENCES transactions(id),
    chat_id INTEGER NOT NULL REFERENCES chats(telegram_chat_id),
    actor_id TEXT NOT NULL REFERENCES users(id),
    request_kind TEXT NOT NULL CHECK (request_kind IN ('EDIT', 'CORRECT')),
    field TEXT NOT NULL CHECK (field IN ('amount', 'category', 'note')),
    expires_at TEXT NOT NULL,
    reply_message_id INTEGER CHECK (reply_message_id > 0)
);

CREATE INDEX telegram_edit_prompts_expiry ON telegram_edit_prompts (expires_at);
