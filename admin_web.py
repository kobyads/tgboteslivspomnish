"""Локальная веб-админка, которая использует базу запущенного бота."""

from contextlib import closing, contextmanager
from hmac import compare_digest
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Thread
from urllib.parse import parse_qs, urlsplit
import webbrowser

from personal import Personal, bounded, parse_task


ASSETS = Path(__file__).with_name("admin_ui")
PAGE_SIZE = 12
ROUTE = r"story-[0-9a-f]{16}"
COOKIE = "keepsake_admin"
REPLY_LABELS = {"feedback": "Первое воспоминание", "memory": "Знакомство", "song": "Трек"}


class AdminError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Dashboard:
    def __init__(self, path, owner, username, access_type):
        self.path = path
        self.owner = owner
        self.username = username
        self.access_type = access_type

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            yield db

    @staticmethod
    def list(db, query, values, page):
        rows = db.execute(query + " LIMIT ? OFFSET ?", (*values, PAGE_SIZE + 1, page * PAGE_SIZE)).fetchall()
        return {"items": [dict(row) for row in rows[:PAGE_SIZE]], "more": len(rows) > PAGE_SIZE, "page": page}

    def invite(self, token):
        return f"https://t.me/{self.username}?start={token}"

    def read(self, path, query):
        raw_page = query.get("page", ["0"])[0]
        if not re.fullmatch(r"[0-9]{1,6}", raw_page):
            raise AdminError(400, "Недопустимый номер страницы.")
        page = int(raw_page)
        with self.connect() as db:
            if path == "/api/overview":
                counts = db.execute("""
                    SELECT (SELECT count(*) FROM activity_users) AS users,
                           (SELECT count(*) FROM personal_stories WHERE owner_id = ?) AS stories,
                           (SELECT count(*) FROM pilot_replies WHERE owner_id = ?) AS replies,
                           (SELECT count(*) FROM personal_tasks t JOIN personal_stories s ON s.route = t.route
                            WHERE s.owner_id = ? AND t.completed_at IS NULL) AS tasks
                """, (self.owner, self.owner, self.owner)).fetchone()
                return {"counts": dict(counts), "pilot": self.invite("vanya"), "username": self.username}
            if path == "/api/users":
                term = query.get("q", [""])[0].strip().lower().lstrip("@")[:100]
                return self.list(db, """
                    SELECT user_id, name, username, first_seen FROM activity_users
                    WHERE instr(lower(name), ?) OR instr(lower(username), ?) OR instr(CAST(user_id AS TEXT), ?)
                    ORDER BY first_seen DESC, user_id DESC
                """, (term, term, term), page) if term.isascii() else self.search_names(db, term, page)
            if path == "/api/stories":
                result = self.list(db, """
                    SELECT s.route, s.story, i.intended_user, i.claimed_by,
                           (SELECT count(*) FROM personal_tasks t WHERE t.route = s.route) AS task_count
                    FROM personal_stories s JOIN invitations i ON i.route = s.route
                    WHERE s.owner_id = ? ORDER BY s.rowid DESC
                """, (self.owner,), page)
                for item in result["items"]:
                    item["title"] = json.loads(item.pop("story"))["title"]
                return result
            if path == "/api/replies":
                raw_uid = query.get("user", [""])[0]
                if raw_uid and not re.fullmatch(r"[0-9]{1,16}", raw_uid):
                    raise AdminError(400, "Недопустимый Telegram ID.")
                result = self.list(db, """
                    SELECT id, user_id, sender, kind, reply, sent_at FROM pilot_replies
                    WHERE owner_id = ? AND (? IS NULL OR user_id = ?) ORDER BY id DESC
                """, (self.owner, int(raw_uid) if raw_uid else None, int(raw_uid) if raw_uid else None), page)
                for item in result["items"]:
                    item["kind"] = REPLY_LABELS.get(item["kind"], item["kind"])
                return result
            if match := re.fullmatch(r"/api/users/([0-9]{1,16})", path):
                uid = int(match[1])
                row = db.execute("""
                    SELECT user_id, name, username, first_seen FROM activity_users WHERE user_id = ?
                """, (uid,)).fetchone()
                if not row:
                    raise AdminError(404, "Пользователь не найден.")
                events = self.list(db, """
                    SELECT description, occurred_at FROM activity_events WHERE user_id = ? ORDER BY id DESC
                """, (uid,), page)
                replies = db.execute(
                    "SELECT count(*) FROM pilot_replies WHERE owner_id = ? AND user_id = ?",
                    (self.owner, uid),
                ).fetchone()[0]
                return {"user": dict(row), "events": events, "replies": replies}
            if match := re.fullmatch(rf"/api/stories/({ROUTE})", path):
                route = match[1]
                row = db.execute("""
                    SELECT s.story, s.invite, i.intended_user, i.claimed_by
                    FROM personal_stories s JOIN invitations i ON i.route = s.route
                    WHERE s.owner_id = ? AND s.route = ?
                """, (self.owner, route)).fetchone()
                if not row:
                    raise AdminError(404, "История не найдена.")
                tasks = self.list(db, """
                    SELECT id, body, days, due_at, notified_at, completed_at FROM personal_tasks
                    WHERE route = ? ORDER BY id DESC
                """, (route,), page)
                return {"story": json.loads(row["story"]), "invite": self.invite(row["invite"]),
                        "intended_user": row["intended_user"], "claimed_by": row["claimed_by"], "tasks": tasks}
        raise AdminError(404, "Страница не найдена.")

    def search_names(self, db, term, page):
        db.create_function("fold", 1, str.casefold)
        return self.list(db, """
            SELECT user_id, name, username, first_seen FROM activity_users
            WHERE instr(fold(name), ?) ORDER BY first_seen DESC, user_id DESC
        """, (term.casefold(),), page)

    def write(self, path, fields):
        access = self.access_type(self.path)
        with closing(access.db) as db:
            personal = Personal(access)
            if path == "/api/stories":
                story, recipient = self.validate_story(fields)
                route = personal.create(self.owner, recipient, story)
                if recipient is not None and db.execute(
                    "SELECT 1 FROM activity_users WHERE user_id = ?", (recipient,),
                ).fetchone():
                    personal.activate_known(recipient)
                return {"route": route}
            if match := re.fullmatch(rf"/api/stories/({ROUTE})/tasks", path):
                route = match[1]
                detail = personal.detail(route)
                if not detail or detail[0] != self.owner:
                    raise AdminError(404, "История не найдена.")
                days, body = parse_task(f"{field(fields, 'days')}\n{field(fields, 'body')}")
                author = bounded(field(fields, "author"), 64)
                task = personal.add_task(route, author, body, days)
                return {"task": task, "has_recipient": detail[3] is not None}
        raise AdminError(404, "Страница не найдена.")

    @staticmethod
    def validate_story(fields):
        recipient = field(fields, "recipient").strip()
        if recipient and (not re.fullmatch(r"[0-9]{1,16}", recipient) or not 0 < int(recipient) < 2**52):
            raise ValueError("Укажи числовой Telegram ID получателя или оставь поле пустым.")
        cards = fields.get("cards")
        if not isinstance(cards, list) or not 1 <= len(cards) <= 12:
            raise ValueError("Добавь от одной до двенадцати глав.")
        story = {"title": bounded(field(fields, "title"), 70),
                 "intro": bounded(field(fields, "intro"), 1500),
                 "cards": [{"title": bounded(field(card, "title"), 60),
                            "text": bounded(field(card, "text"), 2000)} for card in cards]}
        return story, int(recipient) if recipient else None


def field(values, key):
    value = values.get(key) if isinstance(values, dict) else None
    if not isinstance(value, str):
        raise ValueError("Проверь, что все поля формы заполнены.")
    return value


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # The local login URL contains the startup ticket.
        return

    def send(self, status, body=b"", content_type="text/plain; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def json(self, status, value):
        self.send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def authenticated(self):
        try:
            stored = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            return False
        return bool(stored) and compare_digest(stored.value.encode(), self.server.session.encode())

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def handle_request(self, write):
        if self.headers.get("Host") != self.server.host:
            self.json(403, {"error": "Недопустимый адрес админки."})
            return
        try:
            url = urlsplit(self.path)
            if not write and compare_digest(url.path.encode(), self.server.login_path.encode()):
                self.send(303, headers={"Location": "/", "Set-Cookie":
                          f"{COOKIE}={self.server.session}; Path=/; HttpOnly; SameSite=Strict"})
                return
            if not self.authenticated():
                raise AdminError(401, "Открой ссылку админки из окна запуска бота.")
            if write:
                if self.headers.get("Origin") != self.server.origin or self.headers.get_content_type() != "application/json":
                    raise AdminError(403, "Форма открыта с недопустимого адреса.")
                length = self.headers.get("Content-Length", "")
                if not re.fullmatch(r"[0-9]{1,6}", length) or not 0 < int(length) <= 150000:
                    raise AdminError(400, "Не удалось прочитать форму.")
                self.connection.settimeout(8)
                fields = json.loads(self.rfile.read(int(length)))
                self.json(201, self.server.dashboard.write(url.path, fields))
                return
            assets = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
                      "/app.js": ("app.js", "text/javascript")}
            if url.path in assets:
                name, mime = assets[url.path]
                self.send(200, (ASSETS / name).read_bytes(), f"{mime}; charset=utf-8")
            else:
                self.json(200, self.server.dashboard.read(url.path, parse_qs(url.query)))
        except AdminError as error:
            self.json(error.status, {"error": str(error)})
        except (json.JSONDecodeError, UnicodeError):
            self.json(400, {"error": "Не удалось прочитать данные формы."})
        except ValueError as error:
            self.json(400, {"error": str(error)})
        except (TimeoutError, sqlite3.Error):
            self.json(503, {"error": "База сейчас занята. Попробуй ещё раз."})


@contextmanager
def serve(path, owner, username, access_type, *, open_browser=True):
    dashboard = Dashboard(path, owner, username, access_type)
    with LocalServer(("127.0.0.1", 0), Handler) as server:
        server.host = f"127.0.0.1:{server.server_port}"
        server.origin = f"http://{server.host}"
        server.session = secrets.token_urlsafe(32)
        server.login_path = f"/open/{secrets.token_urlsafe(32)}"
        server.dashboard = dashboard
        link = server.origin + server.login_path
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            if open_browser:
                print(f"Веб-админка: {link}", flush=True)
                webbrowser.open(link)
            yield link
        finally:
            server.shutdown()
            thread.join()
