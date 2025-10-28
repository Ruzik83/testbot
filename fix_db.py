import sqlite3

DB_PATH = "database.db"  # bu joyda sening bazang nomini yoz, masalan test.db bo‘lsa, shuni yoz

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# Eski jadvalni o‘chiramiz (agar mavjud bo‘lsa)
cur.execute("DROP TABLE IF EXISTS results")

# To‘g‘ri tuzilma bilan qaytadan yaratamiz
cur.execute("""
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    test_id INTEGER NOT NULL,
    score INTEGER,
    total INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(test_id) REFERENCES tests(id)
)
""")

conn.commit()
conn.close()

print("✅ results jadvali to‘g‘rilandi!")
