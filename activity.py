"""Журнал активности и выборка для админки."""

USERS_PER_PAGE = 8
EVENTS_PER_PAGE = 12


class Activity:
    def __init__(self, db):
        self.db = db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS activity_users (
                user_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                username TEXT NOT NULL,
                first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS activity_events (
                id INTEGER PRIMARY KEY,
                update_id INTEGER NOT NULL UNIQUE,
                user_id INTEGER NOT NULL REFERENCES activity_users(user_id),
                description TEXT NOT NULL,
                occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS activity_events_by_user
                ON activity_events (user_id, id);
        """)

    def record(self, sender, update_id, description):
        name = " ".join(
            part for part in (sender.get("first_name"), sender.get("last_name")) if part
        )
        with self.db:
            self.db.execute("""
                INSERT INTO activity_users (user_id, name, username)
                VALUES (?, ?, ?)
                ON CONFLICT (user_id) DO UPDATE SET
                    name = excluded.name, username = excluded.username
            """, (sender["id"], " ".join(name.split())[:64], sender.get("username", "")[:32]))
            self.db.execute("""
                INSERT INTO activity_events (update_id, user_id, description)
                VALUES (?, ?, ?)
                ON CONFLICT (update_id) DO NOTHING
            """, (update_id, sender["id"], description))

    def users(self, page):
        return self.db.execute("""
            SELECT user_id, name, username FROM activity_users
            ORDER BY first_seen DESC, user_id DESC LIMIT ? OFFSET ?
        """, (USERS_PER_PAGE + 1, page * USERS_PER_PAGE)).fetchall()

    def profile(self, user_id):
        return self.db.execute("""
            SELECT name, username, first_seen FROM activity_users WHERE user_id = ?
        """, (user_id,)).fetchone()

    def events(self, user_id, page):
        return self.db.execute("""
            SELECT description, occurred_at FROM activity_events
            WHERE user_id = ? ORDER BY id DESC LIMIT ? OFFSET ?
        """, (user_id, EVENTS_PER_PAGE + 1, page * EVENTS_PER_PAGE)).fetchall()
