"""The one-shot runs only on the real board: a fresh database with a Nikos
account but none of the listed threads does nothing; a database carrying
the listed threads gets the megathread, the setting, and the fold, once."""
import os, sys, tempfile
from pathlib import Path
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="os_")
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import app as appmod
from werkzeug.security import generate_password_hash
import sqlite3
fails = []
with appmod.app.app_context():
    appmod.init_db(); db = appmod.get_db()
    db.execute("INSERT INTO users (handle, password_hash, created_at, is_admin) VALUES ('Nikos', ?, ?, 1)", (generate_password_hash("pw"), appmod.now_utc_iso()))
    db.commit()
appmod.intro_fold_once()
with appmod.app.app_context():
    if appmod.get_db().execute("SELECT COUNT(*) c FROM messages").fetchone()["c"] != 0 or appmod.get_setting("intro_fold_done"):
        fails.append("the one-shot ran on a fresh database")
    # plant the listed threads at their ids, with welcomes, plus one not intro-looking at a listed id
    db = appmod.get_db()
    subjects = ["Introduction", "Intro", "Hello (recent joiner)", "Re-introduction", "Lurker Intro", "Salutations",
                "Introductee #93", "Public Service Announcement (another intro)"] * 4
    for i, tid in enumerate(appmod.INTRO_FOLD_IDS):
        subj = "Fire everyone *" if i == 0 else subjects[i]
        db.execute("INSERT INTO messages (id, thread_id, parent_id, subject, body, author_name, user_id, created_at, board) VALUES (?, ?, NULL, ?, 'hi', 'x', NULL, '2026-11-30T21:00:00', 'main')", (tid, tid, subj))
        db.execute("INSERT INTO messages (id, thread_id, parent_id, subject, author_name, created_at, board) VALUES (?, ?, ?, 'Welcome*', 'y', '2026-11-30T21:01:00', 'main')", (200000 + i, tid, tid))
    db.commit()
appmod.intro_fold_once()
with appmod.app.app_context():
    db = appmod.get_db()
    mega = db.execute("SELECT * FROM messages WHERE subject = ?", (appmod.INTRO_MEGA_SUBJECT,)).fetchone()
    if mega is None or not mega["pinned"] or mega["author_name"] != "Nikos":
        fails.append("the megathread was not posted pinned under Nikos")
    elif appmod.get_setting("chat_intro_id") != str(mega["id"]):
        fails.append("the setting does not point at the megathread")
    folded = db.execute("SELECT COUNT(*) c FROM messages WHERE parent_id = ?", (mega["id"],)).fetchone()["c"]
    if folded != len(appmod.INTRO_FOLD_IDS) - 1:
        fails.append("folded %d, expected %d" % (folded, len(appmod.INTRO_FOLD_IDS) - 1))
    if db.execute("SELECT parent_id FROM messages WHERE subject = 'Fire everyone *'").fetchone()[0] is not None:
        fails.append("a non-intro at a listed id was folded")
    moved = db.execute("SELECT COUNT(*) c FROM messages WHERE subject = 'Welcome*' AND thread_id = ?"
                       " AND parent_id != ?", (mega["id"], mega["id"])).fetchone()["c"]
    if moved != len(appmod.INTRO_FOLD_IDS) - 1:
        fails.append("welcomes did not follow their intros: %d" % moved)
    done = appmod.get_setting("intro_fold_done")
before = sqlite3.connect(appmod.DB_PATH).execute("SELECT COUNT(*) FROM messages").fetchone()[0]
appmod.intro_fold_once()
if sqlite3.connect(appmod.DB_PATH).execute("SELECT COUNT(*) FROM messages").fetchone()[0] != before:
    fails.append("the one-shot ran twice")
print("FAILURES:\n  " + "\n  ".join(fails) if fails else "ALL PASS", "| done =", done)
sys.exit(1 if fails else 0)
