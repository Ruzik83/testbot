import os

# ===============================
# 🔹 Telegram Bot Asosiy Sozlamalari
# ===============================

# Bot token (sizning tokeningiz)
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8365187456:AAH7-FqZ46Kt3CrptqUpklHMpbj2JGTUyN8")

# Admin ID ro‘yxati
# config.py

ADMIN_IDS = [5078020313, 99250032]

# Admin kod (agar kerak bo‘lsa)
ADMIN_CODE = os.environ.get("ADMIN_CODE", "admin2891")  # bu kod orqali admin bo‘lish mumkin

# ===============================
# 🔹 Ma’lumotlar Bazasi (PostgreSQL)
# ===============================
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://user:pass@localhost:5432/botdb")

# ===============================
# 🔹 Ilova Sozlamalari
# ===============================
TEST_MAX_QUESTIONS = int(os.environ.get("TEST_MAX_QUESTIONS", "40"))
A_THRESHOLD = float(os.environ.get("A_THRESHOLD", "70.0"))

# ===============================
# 🔹 Webhook Sozlamalari (Agar ishlatsangiz)
# ===============================
WEBHOOK_HOST = os.environ.get("WEBHOOK_HOST", "https://your-domain.com")  # o‘zingizning domeningiz bo‘lishi kerak
WEBHOOK_PATH = f"/{BOT_TOKEN}"
WEBHOOK_URL = f"{WEBHOOK_HOST}{WEBHOOK_PATH}"
WEBHOOK_PORT = int(os.environ.get("WEBHOOK_PORT", "8443"))
WEBHOOK_LISTEN = os.environ.get("WEBHOOK_LISTEN", "0.0.0.0")
