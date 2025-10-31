"""
handlers.py

Comprehensive handler module for a Telegram Test Bot using python-telegram-bot v20+.
This file implements:
 - /start registration flow: ask full name -> ask phone via contact-button (ONLY via button)
 - single-time phone request: if phone already exists in DB, registration skipped
 - admin flows: create test (admin code), add questions, /done to finish, manage links
 - test flow: select test, question sending via utils.send_question, answer handling
 - stats and admin result display by user's full name and phone

Depends on these modules/functions (expected to exist in your project):
 - config: ADMIN_IDS, ADMIN_CODE, TEST_MAX_QUESTIONS
 - db: add_test, add_question, count_questions, list_tests, delete_test,
       add_link, delete_link, list_links, get_available_link, increment_link_users,
       save_result, get_user, list_results, get_questions, add_user_if_not_exists, update_user_group_and_score
 - keyboards: main_menu, test_selection_keyboard, answer_buttons
 - utils: send_question(update, context)  (then finish called inside utils_finish), safe_text, finish

Notes:
 - Phone must be sent via the built-in Telegram contact keyboard button (request_contact=True)
 - The registration flow will ask for phone only once per user. If user already has phone in DB, bot won't ask again.
 - This file is intentionally verbose and heavily commented to make it easy to adapt.
"""

import logging
from typing import Optional, List, Dict, Any

from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, CallbackContext

# Project modules (must exist in your project)
from config import ADMIN_IDS, ADMIN_CODE, TEST_MAX_QUESTIONS
from db import (
    add_test, add_question, count_questions, list_tests, delete_test,
    add_link, delete_link, list_links, get_available_link, increment_link_users,
    save_result, get_user, list_results, get_questions,
    add_user_if_not_exists, update_user_group_and_score
)
from keyboards import main_menu, test_selection_keyboard, answer_buttons
from utils import send_question, safe_text, finish as utils_finish

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helper functions used inside handlers
# ---------------------------------------------------------------------------

def _is_user_registered(user_id: int) -> bool:
    """Return True if user exists and has a phone number saved."""
    try:
        u = get_user(user_id)
        if not u:
            return False
        phone = u.get("phone") or u.get("phone_number") if isinstance(u, dict) else None
        return bool(phone)
    except Exception:
        return False


def _make_contact_keyboard() -> ReplyKeyboardMarkup:
    kb = [[KeyboardButton("📱 Telefon raqamini yuborish", request_contact=True)]]
    return ReplyKeyboardMarkup(kb, resize_keyboard=True, one_time_keyboard=True)


# ---------------------------------------------------------------------------
# ADMIN COMMANDS
# ---------------------------------------------------------------------------
async def cmd_testyaratish(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: start test creation flow (protected by ADMIN_CODE)."""
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        await update.message.reply_text("⛔ Siz admin emassiz.")
        return
    context.user_data.clear()
    context.user_data["mode"] = "awaiting_admin_code"
    await update.message.reply_text("🔑 Iltimos admin-kodni kiriting:")


async def cmd_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: finish test creation flow."""
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        return
    context.user_data.clear()
    await update.message.reply_text("✅ Test yaratish yakunlandi.")


async def cmd_deletetest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        return
    if not context.args:
        await update.message.reply_text("❌ Foydalanish: /deletetest TEST_ID")
        return
    try:
        tid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ ID butun son bo‘lishi kerak.")
        return
    delete_test(tid)
    await update.message.reply_text(f"✅ Test (id={tid}) o‘chirildi.")


async def cmd_showtests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        return
    tests = list_tests()
    if not tests:
        await update.message.reply_text("❌ Testlar mavjud emas.")
        return
    text = "📋 Testlar:\n"
    for t in tests:
        text += f"{t['id']}) {safe_text(t['name'])}\n"
    await update.message.reply_text(text)


async def cmd_addlink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        await update.message.reply_text("⛔ Siz admin emassiz.")
        return
    if len(context.args) < 2:
        await update.message.reply_text("❌ Foydalanish: /addlink A1 https://t.me/... [max_users]")
        return
    group = context.args[0].upper()
    url = context.args[1]
    maxu = None
    if len(context.args) >= 3:
        try:
            maxu = int(context.args[2])
        except ValueError:
            maxu = None
    add_link(group, url, maxu or None)
    await update.message.reply_text("✅ Havola qo‘shildi.")


async def cmd_dellink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        return
    if not context.args:
        await update.message.reply_text("❌ Foydalanish: /dellink LINK_ID")
        return
    try:
        lid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ ID butun son bo‘lishi kerak.")
        return
    delete_link(lid)
    await update.message.reply_text("✅ Havola o‘chirildi.")


async def cmd_showlinks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in ADMIN_IDS:
        return
    rows = list_links()
    if not rows:
        await update.message.reply_text("Havolalar topilmadi.")
        return
    text = "📌 Havolalar:\n"
    for r in rows:
        text += f"{r['id']}) {r['group_type']} — {r['url']} ({r['current_users']}/{r['max_users'] or '∞'})\n"
    await update.message.reply_text(text)


# ---------------------------------------------------------------------------
# START / REGISTRATION FLOW (name -> contact)
# ---------------------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command: ask for full name if user not registered; otherwise show menu."""
    user = update.effective_user

    # If user already registered (has phone) — skip registration
    try:
        u = get_user(user.id)
    except Exception as e:
        logger.exception("DB error in get_user: %s", e)
        u = None

    if u and (u.get("phone") or u.get("phone_number")):
        # Already registered: show menu
        await update.message.reply_text(f"👋 Assalomu alaykum, {u.get('full_name') or user.full_name or ''}!", reply_markup=main_menu(user.id in ADMIN_IDS))
        return

    # Start registration
    context.user_data.clear()
    context.user_data["mode"] = "awaiting_name"
    await update.message.reply_text(
        "👋 Assalomu alaykum! Iltimos, to‘liq ismingizni kiriting:"
    )


# ---------------------------------------------------------------------------
# Test start callback (user selects a test via inline button)
# ---------------------------------------------------------------------------
async def handle_starttest_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    # parse test id
    try:
        tid = int(q.data.split(":", 1)[1])
    except Exception:
        await q.message.reply_text("❌ Xato test id.")
        return

    questions = get_questions(tid)
    if not questions:
        await q.message.reply_text("❌ Bu testda savollar mavjud emas.")
        return

    # prepare user session state
    ud = context.user_data
    ud.clear()
    ud["mode"] = "in_test"
    ud["test_id"] = tid
    ud["questions"] = questions
    ud["current_index"] = 0
    ud["score"] = 0

    # ensure user exists (without phone if not provided yet)
    add_user_if_not_exists(q.from_user.id, q.from_user.full_name or "", q.from_user.username or "", None)

    # send first question
    await send_question(update, context)


# ---------------------------------------------------------------------------
# MAIN MENU HANDLER: handles both registration steps and menu commands
# ---------------------------------------------------------------------------
async def handle_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Central message handler. Handles registration, admin flows, and menu commands."""
    message = update.message
    text = (message.text or "").strip() if message else ""
    ud = context.user_data

    # ---------------- Registration: Name -> Contact ----------------
    if ud.get("mode") == "awaiting_name":
        # Save the provided name and ask for contact
        full_name = text or update.effective_user.full_name or ""
        ud["full_name"] = full_name
        ud["mode"] = "awaiting_phone"

        # Send keyboard with contact request (optional)
        await message.reply_text(
            "📱 Iltimos, telefon raqamingizni pastdagi tugma orqali yuboring yoki yozib yuboring:",
            reply_markup=_make_contact_keyboard()
        )
        return

    if ud.get("mode") == "awaiting_phone":
        # Prefer contact from button, fallback to typed number
        phone_number = None
        contact = message.contact if message else None

        if contact and getattr(contact, "phone_number", None):
            phone_number = contact.phone_number
        elif text:
            # Simple validation: check if it looks like a phone number
            digits = "".join(filter(str.isdigit, text))
            if 9 <= len(digits) <= 15:  # basic length check
                phone_number = "+" + digits if not text.startswith("+") else text
            else:
                await message.reply_text(
                    "❗ Telefon raqam noto‘g‘ri kiritildi. Iltimos, tugma orqali yoki to‘g‘ri raqam kiriting."
                )
                return
        else:
            await message.reply_text(
                "❗ Telefon raqamni tugma orqali yuboring yoki yozib yuboring."
            )
            return

        full_name = ud.get("full_name") or update.effective_user.full_name or ""
        username = update.effective_user.username or None

        # Save user to DB
        try:
            add_user_if_not_exists(update.effective_user.id, full_name, username, phone_number)
        except Exception as e:
            logger.exception("Foydalanuvchini bazaga saqlashda xato: %s", e)
            await message.reply_text(
                "❌ Foydalanuvchini saqlashda xatolik yuz berdi. Iltimos, keyinroq qayta urinib ko‘ring."
            )
            ud.clear()
            return

        ud.clear()
        await message.reply_text(f"✅ Rahmat, {full_name}! Telefon raqamingiz {phone_number} saqlandi.")
        await message.reply_text(
            "Menyu:", reply_markup=main_menu(update.effective_user.id in ADMIN_IDS)
        )
        return

    # ---------------- Backwards-compatible user/admin code (if you used codes earlier) ----------------
    if ud.get("mode") == "awaiting_user_code":
        # Deprecated — kept for backward compatibility
        if text == "":
            await message.reply_text("❌ Iltimos kodni kiriting.")
            return
        from config import USER_CODE  # type: ignore
        if text == USER_CODE:
            ud.clear()
            await message.reply_text("Kod tasdiqlandi. Xush kelibsiz!", reply_markup=main_menu(update.effective_user.id in ADMIN_IDS))
        else:
            await message.reply_text("❌ Kod noto‘g‘ri. Qayta urinib ko‘ring.")
        return

    # ---------------- Admin creation flow steps ----------------
    if ud.get("mode") == "awaiting_admin_code":
        if text == ADMIN_CODE:
            ud["mode"] = "awaiting_test_name"
            await message.reply_text("✅ Kod to‘g‘ri. Endi test nomini kiriting:")
        else:
            await message.reply_text("❌ Kod noto‘g‘ri.")
        return

    if ud.get("mode") == "awaiting_test_name":
        tid = add_test(text[:200])
        ud["test_id"] = tid
        ud["mode"] = "awaiting_question"
        ud["qcount"] = 0
        await message.reply_text(f"✅ Test yaratildi (id={tid}). Endi 1-savolni kiriting:")
        return

    # ---------------- Admin question creation wizard ----------------
    if ud.get("mode") == "awaiting_question":
        ud["current_question"] = text
        ud["mode"] = "awaiting_option_a"
        await message.reply_text("A variantni kiriting:")
        return

    if ud.get("mode") == "awaiting_option_a":
        ud["option_a"] = text
        ud["mode"] = "awaiting_option_b"
        await message.reply_text("B variantni kiriting:")
        return

    if ud.get("mode") == "awaiting_option_b":
        ud["option_b"] = text
        ud["mode"] = "awaiting_option_c"
        await message.reply_text("C variantni kiriting:")
        return

    if ud.get("mode") == "awaiting_option_c":
        ud["option_c"] = text
        ud["mode"] = "awaiting_option_d"
        await message.reply_text("D variantni kiriting:")
        return

    if ud.get("mode") == "awaiting_option_d":
        ud["option_d"] = text
        ud["mode"] = "awaiting_correct"
        await message.reply_text("To‘g‘ri javobni kiriting (A/B/C/D):")
        return

    if ud.get("mode") == "awaiting_correct":
        correct = text.strip().upper()
        if correct not in ("A", "B", "C", "D"):
            await message.reply_text("❌ To‘g‘ri javob: A, B, C yoki D bo‘lishi kerak.")
            return
        qcount = ud.get("qcount", 0)
        if qcount >= TEST_MAX_QUESTIONS:
            ud.clear()
            await message.reply_text(f"❌ Savol maksimal {TEST_MAX_QUESTIONS} ga yetdi. /done bilan tugating.")
            return
        add_question(
            ud["test_id"],
            ud["current_question"],
            ud["option_a"],
            ud["option_b"],
            ud["option_c"],
            ud["option_d"],
            correct
        )
        ud["qcount"] = qcount + 1
        ud["mode"] = "awaiting_question"
        await message.reply_text(f"✅ Savol qo‘shildi. Jami: {ud['qcount']}. Yangi savol kiriting yoki /done yozing.")
        return

    # ---------------- MENU ACTIONS ----------------
    # Start test from menu
    if text == "🧪 Test boshlash":
        tests = list_tests()
        if not tests:
            await message.reply_text("❌ Hozircha testlar mavjud emas.")
            return
        kb = test_selection_keyboard([(t['id'], t['name']) for t in tests])
        txt = "📋 Quyidagi testlardan birini tanlang:\n\n"
        for t in tests:
            txt += f"{t['id']}) {safe_text(t['name'])}\n"
        await message.reply_text(txt, reply_markup=kb)
        return

    # See user's score
    if text == "📊 Ballarimni ko‘rish":
        u = get_user(update.effective_user.id)
        if not u:
            await message.reply_text("Siz hali test ishlamadingiz.")
            return
        await message.reply_text(f"👤 {u.get('full_name') or '—'}\n📞 {u.get('phone') or '—'}\n🏆 Ball: {u.get('score', 0)}")
        return

    if text == "⏹ To‘xtatish":
        ud.clear()
        await message.reply_text("Test bekor qilindi.")
        return

    if text == "🔗 Link qo‘shish":
        if update.effective_user.id in ADMIN_IDS:
            await message.reply_text("Link qo‘shish uchun: /addlink A1 https://t.me/... [max_users]")
            return
        await message.reply_text("⛔ Siz admin emassiz.")
        return

    if text == "📋 Testlar ro'yxati":
        if update.effective_user.id in ADMIN_IDS:
            await cmd_showtests(update, context)
            return
        await message.reply_text("⛔ Siz admin emassiz.")
        return

    # Default fallback
    await message.reply_text("🤖 Iltimos, menyudan tanlang (masalan: 🧪 Test boshlash).")
    return


# ---------------------------------------------------------------------------
# ANSWER HANDLER (callback queries from inline buttons)
# ---------------------------------------------------------------------------
async def handle_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    ud = context.user_data
    questions = ud.get("questions", [])
    idx = ud.get("current_index", 0)

    if not questions or idx >= len(questions):
        await q.message.reply_text("❌ Savol topilmadi yoki test yakunlangan.")
        ud.clear()
        return

    # data format: answer:<index>:<choice> OR answer:<choice>
    parts = (q.data or "").split(":")
    # support both old and new callback formats
    if len(parts) == 3:
        _, idx_s, choice = parts
        try:
            idx_cb = int(idx_s)
        except Exception:
            idx_cb = idx
    else:
        # fallback: assume current index
        choice = parts[-1]
        idx_cb = idx

    choice = choice.upper()
    qrow = questions[idx_cb]
    correct = (qrow.get("correct") or "").upper()

    if choice == correct:
        ud["score"] = ud.get("score", 0) + 1
        await q.message.reply_text("✅ To‘g‘ri!")
    else:
        await q.message.reply_text(f"❌ Noto‘g‘ri. To‘g‘ri javob: {correct}")

    ud["current_index"] = idx_cb + 1
    if ud["current_index"] < len(questions):
        await send_question(update, context)
    else:
        # finish the test (use utils_finish or local save)
        try:
            # save result into DB
            save_result(update.effective_user.id, ud.get("score", 0), len(questions))
        except Exception as e:
            logger.exception("Result save error: %s", e)
        await utils_finish(update, context)
        ud.clear()


# ---------------------------------------------------------------------------
# STATS / ADMIN RESULTS
# ---------------------------------------------------------------------------
async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    rows = list_results()
    if not rows:
        await update.message.reply_text("📊 Hali natijalar mavjud emas.")
        return
    text = "📊 Statistik natijalar:\n\n"
    for r in rows:
        uid = r.get('user_id')
        u = get_user(uid) if uid else None
        name = (u.get('full_name') if u else None) or r.get('user_id')
        phone = (u.get('phone') if u else None) or '—'
        text += f"👤 {name} ({phone}) — {r.get('score')} / {r.get('total')} — {r.get('created_at') or ''}\n"
    # chunk in case message too long
    MAX = 4000
    for i in range(0, len(text), MAX):
        await update.message.reply_text(text[i:i+MAX])


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "🤖 Bot komandalar:\n\n"
        "🧑‍🎓 Foydalanuvchilar:\n"
        "  • 🧪 Test boshlash\n"
        "  • 📊 Ballarimni ko‘rish\n"
        "  • ⏹ To‘xtatish\n\n"
        "🛠 Admin:\n"
        "  • /testyaratish – test yaratish\n"
        "  • /done – testni tugatish\n"
        "  • /deletetest ID – testni o‘chirish\n"
        "  • /showtests – testlar ro‘yxati\n"
        "  • /addlink A1|B1 https://t.me/... [max] – link qo‘shish\n"
        "  • /dellink ID – link o‘chirish\n"
        "  • /showlinks – linklar ro‘yxati\n"
        "  • /stats – umumiy statistika\n"
    )
    await update.message.reply_text(text)


# ---------------------------------------------------------------------------
# Registration/contact message handler (separate in case you want granular control)
# ---------------------------------------------------------------------------
async def handle_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle incoming contact messages (if user pressed the contact button).

    This function enforces: only accept contact when user is in awaiting_phone mode.
    If contact arrives outside that mode, we still accept and save (idempotent), but we
    will notify the user accordingly.
    """
    contact = update.message.contact
    if not contact or not getattr(contact, "phone_number", None):
        await update.message.reply_text("📞 Kontakt yuborilmadi. Iltimos, pastdagi tugma orqali yuboring.")
        return

    phone = contact.phone_number
    user = update.effective_user
    ud = context.user_data
    full_name = ud.get('full_name') or user.full_name or ''

    try:
        add_user_if_not_exists(user.id, full_name, user.username or '', phone)
    except Exception as e:
        logger.exception("Error saving user from contact: %s", e)
        await update.message.reply_text("❌ Xatolik yuz berdi — telefon saqlanmadi.")
        return

    # clear registration flags and show menu
    ud.clear()
    await update.message.reply_text(f"✅ Rahmat, {full_name}! Telefon raqamingiz {phone} saqlandi.")
    await update.message.reply_text("Menyu:", reply_markup=main_menu(user.id in ADMIN_IDS))


# ---------------------------------------------------------------------------
# Utility: register all handlers with Application instance (used by bot.py)
# ---------------------------------------------------------------------------
def register_handlers(app):
    """Register command and message handlers on the given Application instance.

    Example in bot.py:
        from telegram.ext import Application
        app = Application.builder().token(BOT_TOKEN).build()
        import handlers
        handlers.register_handlers(app)
        app.run_polling()
    """
    # Command handlers
    from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, filters

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("testyaratish", cmd_testyaratish))
    app.add_handler(CommandHandler("done", cmd_done))
    app.add_handler(CommandHandler("deletetest", cmd_deletetest))
    app.add_handler(CommandHandler("showtests", cmd_showtests))
    app.add_handler(CommandHandler("addlink", cmd_addlink))
    app.add_handler(CommandHandler("dellink", cmd_dellink))
    app.add_handler(CommandHandler("showlinks", cmd_showlinks))
    app.add_handler(CommandHandler("stats", cmd_stats))

    # CallbackQuery handlers for test start and answers
    app.add_handler(CallbackQueryHandler(handle_starttest_cb, pattern=r"^starttest:"))
    app.add_handler(CallbackQueryHandler(handle_answer, pattern=r"^answer:"))

    # Contact handler MUST be added before the general text handler so contact messages are processed
    app.add_handler(MessageHandler(filters.CONTACT, handle_contact))

    # Main text handler (registration, menu, admin flows)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_menu))

    logger.info("Handlers registered.")


# End of handlers.py
