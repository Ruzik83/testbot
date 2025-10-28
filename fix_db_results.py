import sqlite3

conn = sqlite3.connect("bot.db")  # yoki sizning bazangiz nomi
cur = conn.cursor()

# Jadval mavjud bo‘lmasa, yaratamiz
cur.execute("""
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    link TEXT NOT NULL
)
""")

# Agar kerak bo‘lsa, A va B guruhlarini dastlabki linklar bilan kiritamiz
cur.execute("INSERT OR IGNORE INTO groups (name, link) VALUES ('A', 'https://t.me/A_GURUH_LINK')")
cur.execute("INSERT OR IGNORE INTO groups (name, link) VALUES ('B', 'https://t.me/B_GURUH_LINK')")

conn.commit()
conn.close()

print("✅ 'groups' jadvali yaratildi va A/B guruhlari qo‘shildi.")
