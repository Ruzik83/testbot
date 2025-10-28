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
import db

from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, CallbackContext

# Project modules (must exist in your project)
from config import ADMIN_IDS, ADMIN_CODE, TEST_MAX_QUESTIONS
from db import *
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


# def _make_contact_keyboard() -> ReplyKeyboardMarkup:
#     kb = [[KeyboardButton("📱 Telefon raqamini yuborish", request_contact=True)]]
#     return ReplyKeyboardMarkup(kb, resize_keyboard=True, one_time_keyboard=True)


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
    query = update.callback_query
    await query.answer()

    try:
        tid = int(query.data.split(":", 1)[1])
    except Exception:
        await query.message.reply_text("❌ Xato test ID.")
        return

    # Test savollarini DB dan olish
    questions = get_questions(tid)
    if not questions:
        await query.message.reply_text("❌ Bu testda savollar mavjud emas.")
        return

    # User sessionni sozlash
    ud = context.user_data
    ud.clear()
    ud["mode"] = "in_test"
    ud["test_id"] = tid
    ud["current_index"] = 0
    ud["score"] = 0

    add_user_if_not_exists(
        query.from_user.id,
        query.from_user.full_name or "",
        query.from_user.username or "",
        None
    )

    # Test nomini chiqarish
    from db import get_test_name
    name = get_test_name(tid)
    await query.message.reply_text(f"🧪 *{name or 'Test'}* boshlandi!", parse_mode="Markdown")

    # Bu yerda update emas, query.message orqali yuborish kerak
    fake_update = Update(update.update_id, message=query.message)
    await send_question(fake_update, context)



# ---------------------------------------------------------------------------
# MAIN MENU HANDLER: handles both registration steps and menu commands
# ---------------------------------------------------------------------------
async def handle_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    text = (message.text or "").strip() if message else ""
    ud = context.user_data

    # ------------------- TEST JARAYONIDA JAVOB QABUL QILISH -------------------
    if ud.get("mode") == "in_test":
        answer = (text or "").strip()
        qlist = ud["questions"]
        i = ud["current_index"]
        current = qlist[i]

        if answer.upper() not in ("A", "B", "C", "D"):
            await message.reply_text("❌ Iltimos, A, B, C yoki D deb yozing.")
            return

        # To‘g‘ri javob bo‘lsa, ball qo‘shamiz
        if answer.upper() == current["correct"].upper():
            ud["score"] = ud.get("score", 0) + 1

        # Keyingi savolga o‘tamiz
        ud["current_index"] += 1
        i += 1

        # Agar test tugagan bo‘lsa:
        if i >= len(qlist):
            score = ud["score"]
            total = len(qlist)
            test_id = ud.get("test_id")

            # Natijani saqlaymiz
            save_result(update.effective_user.id, test_id, score, total)

            # Natija hisoblangandan keyin:
            percent = int((score / total) * 100)
            group_letter = "A" if percent >= 80 else "B"

            # Bazadan mos guruhni topamiz
            link = db.get_available_group_link(group_letter)
            if not link:
                # Agar yo‘q bo‘lsa — avtomatik yangi guruh yaratamiz
                link = db.create_group_if_needed(group_letter)

            if link:
                group_name = link["group_type"]
                url = link["url"]
                text = (
                    f"✅ Test tugadi!\n"
                    f"Sizning natijangiz: {score}/{total} ({percent}%)\n"
                    f"Siz {group_name} guruhiga yo‘naltirildingiz.\n"
                    f"🔗 Guruh havolasi: {url}"
                )
            else:
                text = (
                    f"✅ Test tugadi!\n"
                    f"Sizning natijangiz: {score}/{total} ({percent}%)\n"
                    f"❌ Hozircha {group_letter} guruhlar mavjud emas. Admin qo‘shishi kerak."
                )

            await update.message.reply_text(text)
            ud.clear()
            return


        # Aks holda keyingi savolni yuboramiz
        ud["current_index"] = i
        await send_question(update, context)
        return

    # ------------------- REGISTRATION: Name -> Phone -------------------
    if ud.get("mode") == "awaiting_name":
        full_name = text or update.effective_user.full_name or ""
        ud["full_name"] = full_name
        ud["mode"] = "awaiting_phone"
        await message.reply_text(
            "📞 Rahmat! Endi telefon raqamingizni kiriting.\n"
            "Masalan: +998901234567 yoki 998901234567 ko‘rinishida yozing:"
        )
        return

    if ud.get("mode") == "awaiting_phone":
        import re
        phone = text.strip().replace(" ", "")
        if not re.match(r"^\+?\d{9,15}$", phone):
            await message.reply_text("❌ Telefon formati noto‘g‘ri. Qayta yozing.")
            return

        full_name = ud.get("full_name") or (update.effective_user.full_name or "")
        username = update.effective_user.username or ""
        user_id = update.effective_user.id

        try:
            add_user_if_not_exists(user_id, full_name, username, phone)
            ud.clear()
            await message.reply_text(f"✅ Rahmat, {full_name}! Telefon raqamingiz saqlandi.")
            await message.reply_text(
                "Menyu:",
                reply_markup=main_menu(update.effective_user.id in ADMIN_IDS)
            )
        except Exception as e:
            logger.exception("❌ Bazaga yozishda xato: %s", e)
            await message.reply_text("❌ Saqlashda xatolik. Keyinroq urinib ko‘ring.")
            ud.clear()
        return

    # ------------------- ADMIN: TEST YARATISH -------------------
    if ud.get("mode") == "awaiting_admin_code":
        if text == ADMIN_CODE:
            ud["mode"] = "awaiting_test_name"
            await message.reply_text("✅ Kod to‘g‘ri. Endi test nomini kiriting:")
        else:
            await message.reply_text("❌ Kod noto‘g‘ri.")
        return

    if ud.get("mode") == "awaiting_test_name":
        tid = add_test(text[:200])
        ud.update({"test_id": tid, "mode": "awaiting_question", "qcount": 0})
        await message.reply_text(f"✅ Test yaratildi (id={tid}). Endi 1-savolni kiriting:")
        return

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
            await message.reply_text("❌ A, B, C yoki D yozing.")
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
        ud["qcount"] = ud.get("qcount", 0) + 1
        ud["mode"] = "awaiting_question"
        await message.reply_text(
            f"✅ Savol qo‘shildi. Jami: {ud['qcount']}. Keyingi savolni yozing yoki /done bosing."
        )
        return

    # ------------------- MENU ACTIONS -------------------
    if text == "🧪 Test boshlash":
        tests = list_tests()
        if not tests:
            await message.reply_text("❌ Hozircha testlar mavjud emas.")
            return

        txt = "📋 Quyidagi testlardan birini tanlang:\n"
        for t in tests:
            txt += f"{t['id']}) {safe_text(t['name'])}\n"
        txt += "\nTest ID yoki nomini yozing (masalan: `1` yoki `Matematika testi`):"
        await message.reply_text(txt, parse_mode="Markdown")
        ud["mode"] = "awaiting_test_choice"
        return

    if ud.get("mode") == "awaiting_test_choice":
        choice = text.strip()
        tid = None
        tests = list_tests()

        if choice.isdigit():
            tid = int(choice)
        else:
            for t in tests:
                if t["name"].lower() == choice.lower():
                    tid = t["id"]
                    break

        if not tid:
            await message.reply_text("❌ Bunday test topilmadi. ID yoki nomni to‘g‘ri yozing.")
            return

        questions = get_questions(tid)
        if not questions:
            await message.reply_text("❌ Bu testda savollar mavjud emas.")
            ud.clear()
            return

        ud.clear()
        ud.update({
            "mode": "in_test",
            "test_id": tid,
            "questions": questions,
            "current_index": 0,
            "score": 0
        })

        await message.reply_text(f"🧪 Test boshlandi! Javobni A/B/C/D shaklida yozing.")
        await send_question(update, context)
        return

    # Agar hech bir shartga to‘g‘ri kelmasa:
    await message.reply_text("🤖 Iltimos, menyudan tanlang yoki tegishli buyruqni yozing.")



    # --- Admin menyular ---
    if text == "📋 Testlar ro'yxati":
        if update.effective_user.id in ADMIN_IDS:
            await cmd_showtests(update, context)
            return
        await message.reply_text("⛔ Siz admin emassiz.")
        return

    # --- Bekor qilish ---
    if text == "⏹ To‘xtatish":
        ud.clear()
        await message.reply_text("Test bekor qilindi.")
        return

    # --- Default javob ---
    await message.reply_text("🤖 Iltimos, menyudan tanlang yoki tegishli buyruqni yozing.")



# ---------------------------------------------------------------------------
# ANSWER HANDLER (callback queries from inline buttons)
# ---------------------------------------------------------------------------
async def handle_answer(update, context):
    q = update.callback_query
    await q.answer()
    ud = context.user_data
    questions = ud.get("questions", [])
    idx = ud.get("current_index", 0)

    if not questions or idx >= len(questions):
        await q.message.reply_text("❌ Savol topilmadi yoki test yakunlangan.")
        ud.clear()
        return

    parts = q.data.split(":")
    if len(parts) == 3:
        _, idx_cb, choice = parts
        idx_cb = int(idx_cb)
    else:
        choice = parts[-1]
        idx_cb = idx

    choice = choice.upper()
    current = questions[idx_cb]
    correct = current.get("correct").upper()

    if choice == correct:
        ud["score"] = ud.get("score", 0) + 1
        await q.message.reply_text("✅ To‘g‘ri!")
    else:
        await q.message.reply_text(f"❌ Noto‘g‘ri. To‘g‘ri javob: {correct}")

    ud["current_index"] = idx_cb + 1
    await send_question(update, context)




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

def register_handlers(app):
    """Barcha handlerlarni ro‘yxatdan o‘tkazuvchi funksiya."""
    from telegram.ext import CommandHandler, MessageHandler, CallbackQueryHandler, filters
    import logging
    logger = logging.getLogger("bot")

    # 🔹 Oddiy komandalar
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

    # 🔹 Testni boshlash (callback orqali)
    app.add_handler(CallbackQueryHandler(handle_starttest_cb, pattern=r"^starttest:"))

    # 🔹 Test javoblarini qayta ishlash (callback orqali)
    app.add_handler(CallbackQueryHandler(handle_answer, pattern=r"^answer:"))

    # 🔹 Foydalanuvchi kontakt yuborsa
    app.add_handler(MessageHandler(filters.CONTACT, handle_contact))

    # 🔹 Matnli xabarlar (menyu, test tanlash, ro‘yxatdan o‘tish, va h.k.)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_menu))

    logger.info("✅ Barcha handlerlar ro‘yxatdan o‘tkazildi.")


# ---------------------------------------------------------------------------
# Utility: register all handlers with Application instance (used by bot.py)
# ---------------------------------------------------------------------------
