.PHONY: gateway

gateway:
	@set -e; \
	set -a; \
	. ./.env; \
	set +a; \
	FAMILYOS_DATABASE="$$PWD/data/telegram-single-test.sqlite3" \
	FAMILYOS_PYTHON=/usr/bin/python3 \
	PICOCLAW_CONFIG="$$PWD/picoclaw/config.json" \
	VISION_BASE_URL="$$AI_BASE_URL" \
	VISION_MODEL="$$AI_MODEL" \
	VISION_API_KEY="$$AI_API_KEY" \
	VISION_PROTOCOL=chat \
	exec ./build/picoclaw-familyos --no-color gateway
