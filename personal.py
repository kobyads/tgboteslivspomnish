"""Личные истории и задания в общей базе бота."""

import json
import secrets


PAGE_SIZE = 8


class Personal:
    def __init__(self, access):
        self.access = access
        self.db = access.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS personal_stories (
                route TEXT PRIMARY KEY,
                owner_id INTEGER NOT NULL,
                invite TEXT NOT NULL,
                story TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS personal_tasks (
                id INTEGER PRIMARY KEY,
                route TEXT NOT NULL,
                author TEXT NOT NULL,
                body TEXT NOT NULL,
                days INTEGER NOT NULL,
                due_at TEXT,
                notified_at TEXT,
                completed_at TEXT,
                FOREIGN KEY (route) REFERENCES personal_stories(route)
            );

            CREATE INDEX IF NOT EXISTS personal_tasks_by_route
                ON personal_tasks (route, id);

            CREATE TABLE IF NOT EXISTS personal_delivery_attempts (
                task_id INTEGER PRIMARY KEY,
                attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS personal_photo_requests (
                user_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                task_id INTEGER NOT NULL,
                PRIMARY KEY (user_id, message_id),
                FOREIGN KEY (task_id) REFERENCES personal_tasks(id)
            );

            CREATE TABLE IF NOT EXISTS personal_shared_photos (
                user_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                PRIMARY KEY (user_id, message_id)
            );
        """)

    def stories(self):
        return {
            route: json.loads(story)
            for route, story in self.db.execute("SELECT route, story FROM personal_stories")
        }

    def create(self, owner_id, recipient, story):
        route = "story-" + secrets.token_hex(8)
        invite = secrets.token_urlsafe(18)
        with self.db:
            self.db.execute(
                "INSERT INTO personal_stories VALUES (?, ?, ?, ?)",
                (route, owner_id, invite, json.dumps(story, ensure_ascii=False)),
            )
            self.db.execute("""
                INSERT INTO invitations (digest, route, intended_user) VALUES (?, ?, ?)
            """, (self.access.digest(invite), route, recipient))
        return route

    def owned(self, owner_id, page):
        return self.db.execute("""
            SELECT route FROM personal_stories WHERE owner_id = ?
            ORDER BY rowid DESC LIMIT ? OFFSET ?
        """, (owner_id, PAGE_SIZE + 1, page * PAGE_SIZE)).fetchall()

    def detail(self, route):
        return self.db.execute("""
            SELECT s.owner_id, s.invite, i.intended_user, i.claimed_by
            FROM personal_stories s JOIN invitations i ON i.route = s.route
            WHERE s.route = ?
        """, (route,)).fetchone()

    def activate_known(self, user_id):
        with self.db:
            self.db.execute("""
                UPDATE invitations SET claimed_by = ?
                WHERE intended_user = ? AND claimed_by IS NULL
                    AND route IN (SELECT route FROM personal_stories)
            """, (user_id, user_id))

    def add_task(self, route, author, body, days):
        with self.db:
            row = self.db.execute("""
                INSERT INTO personal_tasks (route, author, body, days) VALUES (?, ?, ?, ?)
            """, (route, author, body, days))
        return row.lastrowid

    def task(self, task_id):
        return self.db.execute("""
            SELECT t.route, s.owner_id, t.author, t.body, t.days, t.due_at, t.completed_at
            FROM personal_tasks t JOIN personal_stories s ON s.route = t.route
            WHERE t.id = ?
        """, (task_id,)).fetchone()

    def user_tasks(self, user_id, page=0, *, pending=False):
        return self.db.execute("""
            SELECT t.id, t.body, t.completed_at
            FROM invitations i JOIN personal_tasks t ON t.route = i.route
            WHERE i.claimed_by = ? AND (? = 0 OR t.notified_at IS NULL)
            ORDER BY t.id DESC LIMIT ? OFFSET ?
        """, (user_id, pending, PAGE_SIZE + 1, page * PAGE_SIZE)).fetchall()

    def due(self, task_id, days):
        with self.db:
            self.db.execute("""
                UPDATE personal_tasks SET due_at = datetime('now', ?)
                WHERE id = ? AND due_at IS NULL
            """, (f"+{days} days", task_id))

    def notified(self, task_id):
        with self.db:
            self.db.execute("""
                UPDATE personal_tasks SET notified_at = CURRENT_TIMESTAMP WHERE id = ?
            """, (task_id,))

    def pending_notifications(self):
        return self.db.execute("""
            SELECT t.id, i.claimed_by FROM personal_tasks t
            JOIN invitations i ON i.route = t.route
            LEFT JOIN personal_delivery_attempts d ON d.task_id = t.id
            WHERE t.notified_at IS NULL AND t.completed_at IS NULL AND i.claimed_by IS NOT NULL
                AND (d.attempted_at IS NULL OR d.attempted_at < datetime('now', '-5 minutes'))
            ORDER BY t.id LIMIT ?
        """, (PAGE_SIZE,)).fetchall()

    def attempted(self, task_id):
        with self.db:
            self.db.execute("""
                INSERT INTO personal_delivery_attempts (task_id) VALUES (?)
                ON CONFLICT (task_id) DO UPDATE SET attempted_at = CURRENT_TIMESTAMP
            """, (task_id,))

    def complete(self, task_id):
        with self.db:
            self.db.execute("""
                UPDATE personal_tasks SET completed_at = COALESCE(completed_at, CURRENT_TIMESTAMP)
                WHERE id = ?
            """, (task_id,))

    def request_photo(self, user_id, message_id, task_id):
        with self.db:
            self.db.execute("""
                INSERT OR REPLACE INTO personal_photo_requests VALUES (?, ?, ?)
            """, (user_id, message_id, task_id))

    def photo_task(self, user_id, message_id):
        row = self.db.execute("""
            SELECT task_id FROM personal_photo_requests WHERE user_id = ? AND message_id = ?
        """, (user_id, message_id)).fetchone()
        return row[0] if row else None

    def photo_shared(self, user_id, message_id):
        return self.db.execute("""
            SELECT 1 FROM personal_shared_photos WHERE user_id = ? AND message_id = ?
        """, (user_id, message_id)).fetchone() is not None

    def mark_photo_shared(self, user_id, message_id):
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO personal_shared_photos VALUES (?, ?)", (user_id, message_id),
            )


def parse_story(text):
    blocks = text.strip().replace("\r\n", "\n").split("\n\n")
    sections = [block.strip().split("\n", 1) for block in blocks if block.strip()]
    if not 2 <= len(sections) <= 13 or any(len(section) != 2 for section in sections):
        raise ValueError("Нужны вступление и 1–12 глав. Отделяй их пустой строкой.")
    title, intro = sections[0]
    cards = []
    for heading, body in sections[1:]:
        cards.append({"title": bounded(heading, 60), "text": bounded(body, 2000)})
    return {"title": bounded(title, 70), "intro": bounded(intro, 1500), "cards": cards}


def bounded(text, limit):
    value = text.strip()
    if not value or len(value.encode("utf-16-le")) // 2 > limit:
        raise ValueError(f"В этом поле должно быть от 1 до {limit} символов.")
    return value


def parse_task(text):
    days, separator, body = text.strip().partition("\n")
    days = days.strip()
    if not separator or not days.isascii() or not days.isdecimal() or len(days) > 3 or not 1 <= int(days) <= 365:
        raise ValueError("В первой строке укажи число дней от 1 до 365. Ниже напиши само задание.")
    return int(days), bounded(body, 1800)
