ALTER TABLE telegram_edit_prompts ADD COLUMN prompt_message_id INTEGER CHECK (prompt_message_id > 0);

CREATE UNIQUE INDEX telegram_edit_prompts_message ON telegram_edit_prompts (chat_id, prompt_message_id);
