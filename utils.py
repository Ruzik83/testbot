# utils.py
import html
from telegram import Update
from db import get_questions, get_available_group_link, increment_link_users, save_result, create_group_if_needed

from config import A_THRESHOLD

def safe_text(text: str) -> str:
    """HTML xavfsiz matn"""
    return html.escape(text) if text else ""

async def send_question(update, context):
    """
    Savolni foydalanuvchiga yuboradi.
    Inline tugmalar ishlatilmaydi, foydalanuvchi javobni matn orqali yozadi (A/B/C/D).
    """
    ud = context.user_data
    questions = ud.get("questions", [])
    idx = ud.get("current_index", 0)

    if idx >= len(questions):
        # Test tugadi
        score = ud.get("score", 0)
        total = len(questions)
        test_id = ud.get("test_id")  # <-- test_id ni saqlaymiz
        save_result(update.effective_user.id, test_id, score, total)

        # Guruhga yo‘naltirish (threshold: 80% -> A1, aks holda B1)
        group_type = "A1" if score / total >= 0.8 else "B1"
        link = get_available_link(group_type)
        await update.message.reply_text(
            f"✅ Test tugadi!\n🏆 Ball: {score}/{total}\nGuruhga link: {link}"
        )
        ud.clear()
        return

    q = questions[idx]
    # Inline tugmalar o‘rniga matn shaklida ko‘rsatamiz
    msg = (
        f"{q['question']}\n\n"
        f"A: {q['option_a']}\n"
        f"B: {q['option_b']}\n"
        f"C: {q['option_c']}\n"
        f"D: {q['option_d']}\n\n"
        "Javobni A/B/C/D ko‘rinishida yozing:"
    )
    await update.message.reply_text(msg)


async def finish(update: Update, context):
    """
    Testni tugatadi va natijani foydalanuvchiga yuboradi.
    Foydalanuvchi faqat bitta guruhga qo‘shiladi.
    Agar u allaqachon guruhga biriktirilgan bo‘lsa — qayta qo‘shilmaydi.
    """
    ud = context.user_data
    bd = context.bot_data

    if hasattr(update, "callback_query") and update.callback_query:
        msg_container = update.callback_query.message
        user = update.callback_query.from_user
    else:
        msg_container = update.message
        user = update.effective_user

    user_id = user.id
    score = ud.get("score", 0)
    questions = bd.get("questions", []) or ud.get("questions", [])
    total = len(questions) if questions else ud.get("total", 0)
    percent = round((score / total) * 100, 2) if total else 0.0
    test_id = ud.get("test_id")

    # ✅ 1️⃣ Foydalanuvchi allaqachon qaysi guruhda ekanini tekshirish
    from db import get_user_group
    existing_group = get_user_group(user_id)
    if existing_group:
        msg = (
            f"✅ Siz allaqachon {existing_group['group_type']} guruhidasiz.\n"
            f"🔗 Guruh havolasi: {existing_group['url']}"
        )
        await msg_container.reply_text(msg)
        ud.clear()
        return

    # ✅ 2️⃣ Guruhni aniqlaymiz (A yoki B)
    from config import A_THRESHOLD
    group_letter = "A" if percent >= A_THRESHOLD else "B"

    # ✅ 3️⃣ Mos guruhni topamiz yoki yaratamiz
    from db import get_available_group_link, create_group_if_needed, increment_link_users, save_result
    link_row = get_available_group_link(group_letter)
    created_new = False
    if not link_row:
        link_row = create_group_if_needed(group_letter)
        created_new = True

    # ✅ 4️⃣ Natijani saqlaymiz va foydalanuvchini guruhga qo‘shamiz
    if link_row:
        link_id = link_row["id"]
        url = link_row["url"]
        increment_link_users(link_id)
        save_result(user_id, test_id, score, total, link_id)
        msg = (
            f"✅ Test tugadi!\n"
            f"Natijangiz: {score}/{total} ({percent}%)\n"
            f"Siz {link_row['group_type']} guruhiga biriktirildingiz.\n"
            f"🔗 Guruh havolasi: {url}"
        )
        if created_new:
            msg += "\n(🆕 Avtomatik yangi guruh yaratildi)"
    else:
        save_result(user_id, test_id, score, total, None)
        msg = (
            f"✅ Test tugadi!\n"
            f"Natijangiz: {score}/{total} ({percent}%)\n"
            f"❌ Hozircha {group_letter} guruhlar mavjud emas."
        )

    # ✅ 5️⃣ Xabar yuborish
    await msg_container.reply_text(msg)

    # ✅ 6️⃣ Tozalash
    for k in ("test_id", "current_index", "score", "questions"):
        ud.pop(k, None)
