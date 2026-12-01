"""Telegram-бот с личными историями. Python 3.10+."""

import argparse
import getpass
import hashlib
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from activity import Activity, EVENTS_PER_PAGE, USERS_PER_PAGE
from personal import PAGE_SIZE, Personal, parse_story, parse_task
from pilot import Pilot, key as pilot_key


ROOT = Path(__file__).resolve().parent
ROUTE_ID = re.compile(r"[a-z0-9_-]{1,28}\Z")
INVITE = re.compile(r"[A-Za-z0-9_-]{24}\Z")
TOKEN = re.compile(r"[0-9]+:[A-Za-z0-9_-]+\Z")
USERNAME = re.compile(r"[A-Za-z0-9_]{5,32}\Z")
BACK = ("← К главам", "menu")
ADMIN_CALLBACK = re.compile(r"admin:(?:list:([0-9]{1,6})|user:([0-9]{1,16}):([0-9]{1,6}))\Z")
TASK_CALLBACK = re.compile(r"task:(list|open|done|keep|photo):([0-9]{1,19})\Z")


class TelegramError(Exception):
    def __init__(self, code, description, retry_after=0):
        super().__init__(f"Telegram API {code}: {description}")
        self.code = code
        self.retry_after = retry_after


class Telegram:
    def __init__(self, token):
        if not TOKEN.fullmatch(token):
            raise ValueError("Введите действующий токен от BotFather.")
        self.base = f"https://api.telegram.org/bot{token}/"

    def call(self, method, *, upload=None, **fields):
        if upload:
            key, path = upload
            boundary = secrets.token_hex(18)
            parts = []
            for name, value in fields.items():
                if isinstance(value, (dict, list, bool)):
                    value = json.dumps(value, ensure_ascii=False)
                header = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                parts.extend([header.encode(), str(value).encode(), b"\r\n"])
            filename = "attachment" + path.suffix.lower()
            mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            header = (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; '
                f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'
            )
            parts.extend([header.encode(), path.read_bytes(), f"\r\n--{boundary}--\r\n".encode()])
            body = b"".join(parts)
            content_type = f"multipart/form-data; boundary={boundary}"
        else:
            body = json.dumps(fields, ensure_ascii=False).encode()
            content_type = "application/json"

        request = Request(self.base + method, body, {"Content-Type": content_type})
        try:
            with urlopen(request, timeout=40) as response:
                data = json.load(response)
        except HTTPError as error:
            try:
                with error:
                    data = json.load(error)
            except (OSError, ValueError):
                raise TelegramError(error.code, "ошибка HTTP") from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise TelegramError(0, "ошибка соединения или ответа") from None
        if not data.get("ok"):
            raise TelegramError(
                data.get("error_code", 0), data.get("description", "неизвестная ошибка"),
                data.get("parameters", {}).get("retry_after", 0),
            )
        return data["result"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def string(obj, key, limit, context, *, optional=False):
    if optional and key not in obj:
        return
    value = obj.get(key)
    require(
        isinstance(value, str) and value.strip() and len(value.encode("utf-16-le")) // 2 <= limit,
        f"{context}.{key} должно быть текстом длиной до {limit} символов.",
    )


def media_path(base, filename, extensions, max_bytes):
    path = (base / filename).resolve()
    require(path.is_relative_to(base), "Медиафайл должен находиться рядом с файлом историй.")
    require(
        path.suffix.lower() in extensions and path.is_file() and 0 < path.stat().st_size <= max_bytes,
        f"Проверьте наличие, формат и размер медиафайла {filename}.",
    )
    return path


def load_stories(filename):
    filename = filename.resolve()
    data = json.loads(filename.read_text(encoding="utf-8"))
    require(isinstance(data, dict) and data, "Нужен хотя бы один раздел.")
    for route, story in data.items():
        require(ROUTE_ID.fullmatch(route) and isinstance(story, dict), f"Проверьте ID раздела {route}.")
        string(story, "title", 70, route)
        string(story, "intro", 1500, route)
        cards = story.get("cards")
        require(isinstance(cards, list) and 1 <= len(cards) <= 12, f"{route}.cards должно содержать 1–12 карточек.")
        for index, card in enumerate(cards, start=1):
            context = f"{route}, карточка {index}"
            require(isinstance(card, dict), f"{context}: нужен объект.")
            string(card, "title", 60, context)
            string(card, "text", 2000, context)
            if "photo" in card:
                string(card, "photo", 300, context)
                card["photo"] = media_path(filename.parent, card["photo"], (".jpg", ".jpeg", ".png"), 10_000_000)
            if "audio" in card:
                audio = card["audio"]
                require(isinstance(audio, dict), f"{context}.audio: нужен объект.")
                string(audio, "title", 60, context)
                require(("file" in audio) != ("url" in audio), f"{context}.audio: укажите file или url.")
                if "file" in audio:
                    string(audio, "file", 300, context)
                    audio["file"] = media_path(filename.parent, audio["file"], (".mp3", ".m4a"), 50_000_000)
                else:
                    string(audio, "url", 900, context)
                    url = urlsplit(audio["url"])
                    require(url.scheme == "https" and url.hostname, f"{context}.audio: нужна ссылка HTTPS.")
            for key in ("riddle", "reflection"):
                if key not in card:
                    continue
                section = card[key]
                field = f"{context}.{key}"
                require(isinstance(section, dict), f"{field}: нужен объект.")
                string(section, "prompt", 600, field)
                choices = section.get("choices")
                require(isinstance(choices, list) and 2 <= len(choices) <= 5, f"{field}: нужно 2–5 вариантов.")
                for choice in choices:
                    require(isinstance(choice, dict), f"{field}: для варианта нужен объект.")
                    string(choice, "label", 55, field)
                    string(choice, "reply", 800, field)
                if key == "riddle":
                    string(section, "teaser", 500, field)
                    string(section, "hint", 500, field)
                    answer = section.get("answer")
                    require(type(answer) is int and 0 <= answer < len(choices), f"{field}.answer: укажите индекс ответа с нуля.")
            require(not ("riddle" in card and "reflection" in card), f"{context}: выберите riddle или reflection.")
    return data


class Access:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        with self.db:
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS invitations (
                    digest TEXT PRIMARY KEY, route TEXT NOT NULL,
                    intended_user INTEGER, claimed_by INTEGER
                )
            """)

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def create(self, route, intended_user):
        token = secrets.token_urlsafe(18)
        with self.db:
            self.db.execute(
                "INSERT INTO invitations (digest, route, intended_user) VALUES (?, ?, ?)",
                (self.digest(token), route, intended_user),
            )
        return token

    def claim(self, token, user):
        digest = self.digest(token)
        with self.db:
            self.db.execute("""
                UPDATE invitations SET claimed_by = ?
                WHERE digest = ? AND claimed_by IS NULL
                    AND (intended_user IS NULL OR intended_user = ?)
            """, (user, digest, user))
            row = self.db.execute(
                "SELECT route FROM invitations WHERE digest = ? AND claimed_by = ?", (digest, user),
            ).fetchone()
        return row[0] if row else None

    def routes(self, user):
        return [
            row[0] for row in self.db.execute("""
                SELECT route FROM invitations WHERE claimed_by = ?
                GROUP BY route ORDER BY MAX(rowid) DESC
            """, (user,))
        ]


def button(label, data):
    return {"text": label, "callback_data": data}


def valid_id(value):
    return bool(re.fullmatch(r"[0-9]{1,16}", value)) and 0 < int(value) < 2**52


def page_buttons(prefix, page, has_next):
    buttons = []
    if page:
        buttons.append(button("← Предыдущая", f"{prefix}:{page - 1}"))
    if has_next and page < 999999:
        buttons.append(button("Следующая →", f"{prefix}:{page + 1}"))
    return [buttons] if buttons else []


class Bot:
    def __init__(self, api, stories, access, admin_ids=(), username="", pilot_audio=None):
        self.api = api
        self.access = access
        admin_ids = tuple(admin_ids)
        self.admin_ids = frozenset(admin_ids)
        self.activity = Activity(access.db) if self.admin_ids else None
        self.personal = Personal(access)
        self.stories = {**stories, **self.personal.stories()}
        self.username = username
        self.drafts = {}
        self.external_version = None
        self.pilot = Pilot(self, access.db, next(iter(admin_ids), None), TelegramError, pilot_audio)

    def show(self, chat, text, rows, message=None, *, preview=None):
        keyboard = {"inline_keyboard": rows}
        options = {"link_preview_options": {"is_disabled": not preview}} if preview is not None else {}
        if message is not None:
            try:
                self.api.call("editMessageText", chat_id=chat, message_id=message, text=text, reply_markup=keyboard, **options)
                return
            except TelegramError as error:
                if "message is not modified" in str(error).lower():
                    return
                if error.code != 400:
                    raise
        self.api.call("sendMessage", chat_id=chat, text=text, reply_markup=keyboard, protect_content=True, **options)

    def home(self, chat, user, message=None, *, unavailable=False, choose=False):
        routes = [route for route in self.access.routes(user) if route in self.stories]
        if len(routes) == 1 and not unavailable and not choose:
            self.navigate(chat, routes[0], "menu", message=message)
            return
        rows = [[button(self.stories[route]["title"], f"{route}|menu")] for route in routes]
        if "demo" in self.stories:
            rows.append([button("Открыть пример", "demo|menu")])
        if self.personal.user_tasks(user):
            rows.append([button("Мои задания", "task:list:0")])
        if unavailable:
            text = "Эта ссылка недоступна. Новый личный раздел можно открыть по приглашению."
        elif routes or choose:
            text = "Какую историю открыть?"
        else:
            text = "Здесь хранятся личные истории. Открой свою ссылку-приглашение или загляни в пример."
        self.show(chat, text, rows, message)

    def admin(self, chat, user_id=None, page=0, message=None):
        if user_id is None:
            users = self.activity.users(page)
            rows = [
                [button("Создать личную историю", "author:new")],
                [button("Мои истории", "author:list:0")],
            ]
            if chat == self.pilot.owner:
                rows.append([pilot_key("Ответы на историю Вани", "inbox", 0)])
            for uid, name, username in users[:USERS_PER_PAGE]:
                label = f"{name} · @{username}" if name and username else name or (f"@{username}" if username else str(uid))
                rows.append([button(label[:64], f"admin:user:{uid}:0")])
            text = f"Пользователи · страница {page + 1}"
            if not users:
                text += "\n\nЗаписей пока нет."
            has_next = len(users) > USERS_PER_PAGE
            page_key = "admin:list"
        else:
            profile = self.activity.profile(user_id)
            if profile is None:
                self.show(chat, "Пользователь не найден.", [[button("← К списку", "admin:list:0")]], message)
                return
            name, username, first_seen = profile
            identity = f"{name or 'Без имени'}" + (f" · @{username}" if username else "")
            events = self.activity.events(user_id, page)
            lines = [f"{date[:16]}  {action}" for action, date in events[:EVENTS_PER_PAGE]]
            text = f"{identity}\nTelegram ID {user_id}\nПервый визит {first_seen[:16]} UTC"
            text += f"\n\nДействия · страница {page + 1} · UTC\n" + ("\n".join(lines) or "Записей нет.")
            has_next = len(events) > EVENTS_PER_PAGE
            page_key = f"admin:user:{user_id}"
            rows = [[button("← К списку", "admin:list:0")]]
            rows.insert(0, [button("Создать историю для этого человека", f"author:new:{user_id}")])
        rows.extend(page_buttons(page_key, page, has_next))
        self.show(chat, text, rows, message)

    def author_action(self, user, data, message):
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        value = parts[2] if len(parts) == 3 else ""
        if action == "new":
            if value and not valid_id(value):
                return
            self.drafts[user] = ("story", int(value)) if value else ("recipient", None)
            text = self.story_prompt() if value else (
                "Пришли числовой Telegram ID получателя. Его можно узнать командой /id. "
                "Если ID пока неизвестен, пришли знак минус. Тогда история закрепится "
                "за первым аккаунтом, который откроет ссылку.\n\n/cancel — отмена."
            )
            self.show(user, text, [], message)
        elif action == "list" and re.fullmatch(r"[0-9]{1,6}", value):
            page = int(value)
            stories = self.personal.owned(user, page)
            rows = [[button(self.stories[route]["title"], f"author:view:{route}")]
                    for route, in stories[:PAGE_SIZE]]
            rows.extend(page_buttons("author:list", page, len(stories) > PAGE_SIZE))
            rows.append([button("← Админка", "admin:list:0")])
            self.show(user, "Мои личные истории" if stories else "На этой странице историй нет.", rows, message)
        elif action in ("view", "assign") and value:
            detail = self.personal.detail(value)
            if not detail or detail[0] != user:
                self.show(user, "Эта история недоступна.", [], message)
                return
            if action == "assign":
                self.drafts[user] = ("task", value)
                self.show(user, "Пришли срок в днях первой строкой, затем текст задания. "
                          "Следующее сообщение сохраню и отправлю получателю после активации ссылки.\n\n"
                          "14\nСходи на рыбалку и сделай пару фото для себя. Если захочешь, пришли мне одно.\n\n"
                          "/cancel — отмена.", [], message)
            else:
                self.author_story(user, value, message)

    @staticmethod
    def story_prompt():
        return (
            "Пришли историю одним сообщением. Первая строка — название, под ней вступление. "
            "Затем через пустую строку — название и текст каждой главы. Например\n\n"
            "Наши истории\nТут собрал то, что мне напоминает о тебе.\n\n"
            "С чего всё началось\nПомнишь тот термос?\n\n"
            "Рыбалка\nВ следующий раз ты выбираешь место.\n\n"
            "/cancel — отмена."
        )

    def author_story(self, user, route, message=None):
        _, invite, intended, claimed = self.personal.detail(route)
        link = f"https://t.me/{self.username}?start={invite}"
        status = f"Открыта аккаунтом {claimed}" if claimed else (
            f"Ссылка привязана к Telegram ID {intended}" if intended else "Ссылку ещё никто не активировал"
        )
        self.show(user, f'{self.stories[route]["title"]}\n{status}\n\nСсылка для получателя\n{link}', [
            [button("Добавить задание", f"author:assign:{route}")],
            [button("← Мои истории", "author:list:0")],
        ], message)

    def author_text(self, user, sender, text):
        step, value = self.drafts[user]
        try:
            if step == "recipient":
                if text.strip() != "-" and not valid_id(text.strip()):
                    raise ValueError("Пришли числовой Telegram ID или знак минус.")
                self.drafts[user] = ("story", None if text.strip() == "-" else int(text.strip()))
                self.show(user, self.story_prompt(), [])
                return
            if step == "story":
                story = parse_story(text)
            else:
                days, body = parse_task(text)
        except ValueError as error:
            self.show(user, f"{error}\n\nПопробуй ещё раз или отправь /cancel.", [])
            return

        self.drafts.pop(user)
        if step == "story":
            route = self.personal.create(user, value, story)
            self.stories[route] = story
            if value is not None and self.activity.profile(value):
                self.personal.activate_known(value)
            self.author_story(user, route)
            return
        author = (sender.get("first_name") or "Автор истории").strip()[:64]
        task_id = self.personal.add_task(value, author, body, days)
        recipient = self.personal.detail(value)[3]
        if recipient is None:
            status = "Задание сохранено. Бот покажет его, когда человек активирует ссылку."
        elif self.deliver_task(recipient, task_id):
            status = "Задание отправлено."
        else:
            status = "Доставить уведомление сейчас не удалось. Задание доступно получателю в /tasks."
        self.show(user, status, [[button("← К истории", f"author:view:{value}")]])

    def pending_tasks(self, user):
        for task_id, _, _ in self.personal.user_tasks(user, pending=True)[:PAGE_SIZE]:
            if not self.deliver_task(user, task_id):
                break

    def deliver_task(self, user, task_id):
        self.personal.attempted(task_id)
        try:
            self.task_view(user, task_id)
        except TelegramError:
            return False
        self.personal.notified(task_id)
        return True

    def list_tasks(self, user, page=0, message=None):
        tasks = self.personal.user_tasks(user, page)
        rows = [[button(("✓ " if done else "") + " ".join(body.split())[:55], f"task:open:{task_id}")]
                for task_id, body, done in tasks[:PAGE_SIZE]]
        rows.extend(page_buttons("task:list", page, len(tasks) > PAGE_SIZE))
        rows.append([button("← К историям", "home")])
        self.show(user, "Мои задания" if tasks else "На этой странице заданий нет.", rows, message)

    def task_view(self, user, task_id, message=None):
        route, _, author, body, days, due, completed = self.personal.task(task_id)
        if route not in self.stories:
            self.stories.update(self.personal.stories())
        if due is None:
            self.personal.due(task_id, days)
            due = self.personal.task(task_id)[5]
        date = f"{due[8:10]}.{due[5:7]}.{due[:4]} {due[11:16]}"
        text = f'Задание от {author} · {self.stories[route]["title"]}\n\n{body}\n\nСрок до {date} UTC'
        rows = [[button("📷 Отправить фото автору", f"task:photo:{task_id}")]]
        if completed:
            text += "\n✓ Отмечено как выполненное"
        else:
            rows.append([button("Готово", f"task:done:{task_id}"),
                         button("Оставлю фото себе", f"task:keep:{task_id}")])
        rows.append([button("Мои задания", "task:list:0")])
        self.show(user, text, rows, message)

    def task_action(self, query, user, data, message):
        match = TASK_CALLBACK.fullmatch(data)
        if not match:
            self.ack(query)
            return
        action, raw_id = match.groups()
        number = int(raw_id)
        if action == "list" and number <= 999999:
            self.ack(query)
            self.list_tasks(user, number, message)
            return "Открыл список заданий"
        task = self.personal.task(number) if 0 < number < 2**63 else None
        if not task or task[0] not in self.access.routes(user):
            self.ack(query, text="Это задание недоступно.")
            return
        self.ack(query)
        if action == "photo":
            if task[1] not in self.admin_ids:
                self.show(user, "Автор сейчас не может получить фото.", [])
                return
            prompt = self.api.call(
                "sendMessage", chat_id=user,
                text=f"Пришли фото ответом на это сообщение, чтобы отправить его автору ({task[2]}). "
                     "Можешь ответить несколько раз или закрыть запрос.",
                reply_markup={"force_reply": True}, protect_content=True,
            )
            self.personal.request_photo(user, prompt["message_id"], number)
            return "Нажал «Отправить фото автору»"
        elif action in ("open", "done", "keep"):
            if action != "open":
                self.personal.complete(number)
            self.task_view(user, number, message)
            return {"open": "Открыл задание", "done": "Нажал «Готово»",
                    "keep": "Нажал «Оставлю фото себе»"}[action]

    def share_photo(self, message):
        user = message["from"]["id"]
        message_id = message["message_id"]
        reply = message.get("reply_to_message") or {}
        task_id = self.personal.photo_task(user, reply.get("message_id"))
        if task_id is None:
            return
        task = self.personal.task(task_id)
        if not task or task[0] not in self.access.routes(user) or task[1] not in self.admin_ids:
            self.show(user, "Это задание недоступно для отправки фото.", [])
            return
        sender = message["from"]
        name = " ".join((sender.get("first_name") or "").split())[:64]
        caption = f"Фото от {name or 'получателя'} · Telegram ID {user}\n{task[3][:200]}"
        if not self.personal.photo_shared(user, message_id):
            try:
                self.api.call("sendPhoto", chat_id=task[1], photo=message["photo"][-1]["file_id"], caption=caption)
            except TelegramError:
                self.show(user, "Фото не удалось отправить. Попробуй чуть позже.", [])
                return
            self.personal.mark_photo_shared(user, message_id)
        self.show(user, "Фото отправлено автору.", [[button("К заданию", f"task:open:{task_id}")]])
        return "Отправил фото к заданию"

    def navigate(self, chat, route, action, index=None, choice=None, message=None):
        story = self.stories[route]
        cards = story["cards"]

        def key(label, target, card_index=None, option=None):
            data = "|".join(str(part) for part in (route, target, card_index, option) if part is not None)
            return button(label, data)

        if action == "menu":
            rows = [[key(card["title"], "open", i)] for i, card in enumerate(cards)]
            if self.personal.user_tasks(chat):
                rows.append([button("Мои задания", "task:list:0")])
            rows.append([button("← Все истории", "home")])
            text = f'{story["title"]}\n\n{story["intro"]}'
            self.show(chat, text, rows, message)
            return f'Открыл историю · {story["title"]}'
        if index is None or not 0 <= index < len(cards):
            return
        card = cards[index]
        riddle = card.get("riddle")
        reflection = card.get("reflection")
        chapter = f'{story["title"]} / {card["title"]}'

        if action in ("audio", "photo"):
            try:
                if action == "audio" and "file" in card.get("audio", {}):
                    audio = card["audio"]
                    self.api.call("sendAudio", chat_id=chat, title=audio["title"], protect_content=True,
                                  upload=("audio", audio["file"]))
                    return f"Открыл музыку · {chapter}"
                if action == "photo" and "photo" in card:
                    self.api.call("sendPhoto", chat_id=chat, protect_content=True, upload=("photo", card["photo"]))
                    return f"Открыл фото · {chapter}"
            except OSError:
                self.api.call("sendMessage", chat_id=chat, text="Это вложение сейчас недоступно.")
            except TelegramError as error:
                if error.code not in (0, 400):
                    raise
                self.api.call("sendMessage", chat_id=chat, text="Не удалось открыть вложение. Попробуй чуть позже.")
            return

        back = [key(*BACK)]
        if riddle and action in ("open", "hint", "answer"):
            note = ""
            if action == "hint":
                note = riddle["hint"]
            if action == "answer":
                if choice is None or not 0 <= choice < len(riddle["choices"]):
                    return
                note = riddle["choices"][choice]["reply"]
                if choice == riddle["answer"]:
                    self.card(chat, route, index, card, key, message, prefix=note)
                    return f'Ответил «{riddle["choices"][choice]["label"]}» · {chapter}'
            text = "\n\n".join(filter(None, (card["title"], riddle["teaser"], riddle["prompt"], note)))
            rows = [[key(option["label"], "answer", index, i)] for i, option in enumerate(riddle["choices"])]
            if action != "hint":
                rows.append([key("💡 Подсказка", "hint", index)])
            rows.append([key("Пропустить и открыть", "reveal", index)])
            self.show(chat, text, rows + [back], message)
            descriptions = {"open": "Открыл загадку", "hint": "Взял подсказку"}
            if action == "answer":
                return f'Ответил «{riddle["choices"][choice]["label"]}» · {chapter}'
            return f"{descriptions[action]} · {chapter}"

        if action == "reflect" and reflection:
            text = reflection["prompt"]
            if choice is not None:
                if not 0 <= choice < len(reflection["choices"]):
                    return
                text = reflection["choices"][choice]["reply"]
            rows = [[key(option["label"], "reflect", index, i)]
                    for i, option in enumerate(reflection["choices"])] if choice is None else []
            label = "Пропустить вопрос" if choice is None else "← К письму"
            target = "skip_reflection" if choice is None else "reveal"
            self.show(chat, text, rows + [[key(label, target, index)], back], message)
            event = "Открыл финальный вопрос" if choice is None else f'Выбрал «{reflection["choices"][choice]["label"]}»'
            return f"{event} · {chapter}"
        if action in ("open", "reveal") or (action == "skip_reflection" and reflection):
            self.card(chat, route, index, card, key, message)
            event = "Открыл главу"
            if action == "reveal" and riddle:
                event = "Пропустил загадку"
            elif action == "skip_reflection":
                event = "Пропустил финальный вопрос"
            return f"{event} · {chapter}"

    def card(self, chat, route, index, card, key, message, *, prefix=""):
        rows = []
        if "audio" in card:
            audio = card["audio"]
            label = f'🎧 {audio["title"]}'
            rows.append([{"text": label, "url": audio["url"]} if "url" in audio else key(label, "audio", index)])
        if "photo" in card:
            rows.append([key("📷 Открыть фото", "photo", index)])
        if "reflection" in card:
            rows.append([key("Выбрать, что взять с собой", "reflect", index)])
        if index + 1 < len(self.stories[route]["cards"]):
            rows.append([key("Следующая глава →", "open", index + 1)])
        rows.append([key(*BACK)])
        text = "\n\n".join(filter(None, (prefix, card["title"], card["text"])))
        self.show(chat, text, rows, message)

    def on_message(self, message):
        chat = message["chat"]
        if chat["type"] != "private":
            return
        user = message["from"]["id"]
        text = message.get("text") or ""
        if not text.startswith("/") and self.pilot.receive(message):
            return
        if message.get("photo"):
            return self.share_photo(message)
        parts = text.split(maxsplit=1)
        if not parts:
            return
        command = parts[0].split("@", 1)[0].lower()
        if command == "/vanya" or (command == "/start" and len(parts) == 2 and parts[1] == "vanya"):
            self.pilot.intro(user)
            return "Запустил бота · История Вани" if command == "/start" else "Открыл историю Вани"
        if command in ("/start", "/menu", "/tasks"):
            self.personal.activate_known(user)
        if command == "/cancel" and user in self.drafts:
            self.drafts.pop(user)
            self.show(chat["id"], "Черновик отменён.", [[button("Админка", "admin:list:0")]])
            return
        if user in self.drafts and user in self.admin_ids and not command.startswith("/"):
            self.author_text(user, message["from"], text)
            return
        if command == "/tasks":
            self.pending_tasks(user)
            self.list_tasks(user)
            return "Открыл список заданий"
        if command == "/id":
            self.show(chat["id"], f"Твой Telegram ID — {user}", [])
            return
        if command == "/admin":
            if user in self.admin_ids:
                self.admin(chat["id"])
            else:
                self.show(chat["id"], "Админка недоступна.", [])
            return
        if command == "/privacy":
            text = "Бот сохраняет доступ к личным историям по Telegram ID."
            text += " Фото из задания отправляется автору только после кнопки «Отправить фото» и ответа на сообщение бота."
            if self.activity:
                text += (
                    " Владелец также видит имя, username, время, действия в главах и выбранные варианты ответов. "
                    "Переписка вне вопросов бота и переходы по внешним ссылкам в журнал не попадают."
                )
            text += " Добровольные ответы на историю Вани хранятся отдельно и доступны только её автору."
            self.show(chat["id"], text, [])
            return
        if command == "/start" and len(parts) == 2:
            token = parts[1].strip()
            route = self.access.claim(token, user) if INVITE.fullmatch(token) else None
            if route in self.stories:
                self.navigate(chat["id"], route, "menu")
                self.pending_tasks(user)
                return f'Запустил бота по приглашению · {self.stories[route]["title"]}'
            else:
                self.home(chat["id"], user, unavailable=True)
                self.pending_tasks(user)
            return "Запустил бота"
        elif command in ("/start", "/menu"):
            self.home(chat["id"], user)
            self.pending_tasks(user)
            return "Запустил бота" if command == "/start" else "Открыл меню"
        elif command == "/demo" and "demo" in self.stories:
            return self.navigate(chat["id"], "demo", "menu")

    def on_callback(self, query):
        msg = query.get("message", {})
        chat = msg.get("chat", {})
        if chat.get("type") != "private":
            self.ack(query)
            return
        user = query["from"]["id"]
        data = query.get("data") or ""
        if data.startswith("pilot:"):
            return self.pilot.callback(query, user, data, msg["message_id"])
        if data.startswith("author:"):
            if user not in self.admin_ids:
                self.ack(query, text="Админка недоступна.")
                return
            self.ack(query)
            self.author_action(user, data, msg["message_id"])
            return
        if data.startswith("task:"):
            return self.task_action(query, user, data, msg["message_id"])
        if data.startswith("admin:"):
            if user not in self.admin_ids:
                self.ack(query, text="Админка недоступна.")
                return
            match = ADMIN_CALLBACK.fullmatch(data)
            self.ack(query)
            if match:
                list_page, profile_user, event_page = match.groups()
                if list_page is not None:
                    self.admin(chat["id"], page=int(list_page), message=msg["message_id"])
                else:
                    self.admin(chat["id"], int(profile_user), int(event_page), msg["message_id"])
            return
        if data == "home":
            self.ack(query)
            self.home(chat["id"], user, msg["message_id"], choose=True)
            return "Открыл меню историй"
        parts = data.split("|")
        route = parts[0]
        if route not in self.stories or (route != "demo" and route not in self.access.routes(user)):
            self.ack(query, text="Эта история недоступна.")
            return
        self.ack(query)
        if not 2 <= len(parts) <= 4 or any(not part.isascii() or not part.isdigit() or len(part) > 2 for part in parts[2:]):
            return
        index, choice = ([int(part) for part in parts[2:]] + [None, None])[:2]
        return self.navigate(chat["id"], route, parts[1], index, choice, msg["message_id"])

    def ack(self, query, **fields):
        try:
            self.api.call("answerCallbackQuery", callback_query_id=query["id"], **fields)
        except TelegramError as error:
            if error.code != 400:
                raise

    def update(self, update):
        for field, handler in (("message", self.on_message), ("callback_query", self.on_callback)):
            if field in update:
                payload = update[field]
                event = handler(payload)
                if event and self.activity:
                    self.activity.record(payload["from"], update["update_id"], event)
                return

    def refresh_stories(self):
        version = self.access.db.execute("PRAGMA data_version").fetchone()[0]
        if version != self.external_version:
            self.stories.update(self.personal.stories())
            self.external_version = version

    def run(self, web_admin=False):
        offset = 0
        while True:
            try:
                if web_admin:
                    self.refresh_stories()
                    for task_id, user_id in self.personal.pending_notifications():
                        self.deliver_task(user_id, task_id)
                updates = self.api.call(
                    "getUpdates", offset=offset, timeout=5 if web_admin else 25,
                    allowed_updates=["message", "callback_query"],
                )
                if web_admin:
                    self.refresh_stories()
            except TelegramError as error:
                if error.code in (401, 404):
                    raise ValueError("Telegram не принял токен.") from None
                if error.code == 409:
                    raise ValueError("У бота уже работает другой экземпляр или настроен webhook.") from None
                logging.warning("Не удалось получить сообщения. Повторяем подключение.")
                time.sleep(error.retry_after or 3)
                continue
            for update in updates:
                try:
                    self.update(update)
                except TelegramError as error:
                    if error.code == 429:
                        time.sleep(error.retry_after or 3)
                        break
                    logging.warning("Не удалось обработать сообщение. Код Telegram API: %s", error.code)
                offset = update["update_id"] + 1


def main():
    parser = argparse.ArgumentParser(description="Телеграм-бот «Если вспомнишь».")
    parser.add_argument("--stories", type=Path, default=ROOT / "stories.json")
    parser.add_argument("--db", type=Path, default=ROOT / "access.sqlite3")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="проверить файл историй и вложения")
    run = commands.add_parser("run", help="запустить бота")
    run.add_argument("--admin-id", type=int, action="append", default=[], help="Telegram ID администратора")
    run.add_argument("--web-admin", action="store_true", help="открыть локальную веб-админку")
    run.add_argument("--pilot-audio", type=Path, help="локальный MP3 или M4A для общей истории")
    invite = commands.add_parser("invite", help="создать одноразовую ссылку на личную историю")
    invite.add_argument("route", help="ID раздела из stories.json")
    invite.add_argument("--username", help="имя бота без @")
    invite.add_argument("--user-id", type=int, help="привязать ссылку к Telegram ID получателя")
    args = parser.parse_args()
    try:
        stories = load_stories(args.stories)
        if args.command == "check":
            print(f"Проверено разделов: {len(stories)}. ID: {', '.join(stories)}")
            return
        if args.command == "invite":
            require(args.route in stories and args.route != "demo", "Укажите ID личной истории из файла.")
            require(args.user_id is None or 0 < args.user_id < 2**52, "Введите действительный Telegram ID.")
            username = args.username or os.environ.get("BOT_USERNAME", "")
            require(USERNAME.fullmatch(username), "Укажите имя бота без @ через --username или BOT_USERNAME.")
            token = Access(args.db).create(args.route, args.user_id)
            print(f"https://t.me/{username}?start={token}")
            return
        if args.web_admin and not args.admin_id:
            owner = input("Твой числовой Telegram ID (команда /id у бота): ").strip()
            require(valid_id(owner), "Введите действительный Telegram ID администратора.")
            args.admin_id.append(int(owner))
        require(all(0 < uid < 2**52 for uid in args.admin_id), "Введите действительный Telegram ID администратора.")
        audio = None
        if args.pilot_audio:
            audio = args.pilot_audio.resolve()
            require(audio.suffix.lower() in (".mp3", ".m4a") and audio.is_file() and
                    0 < audio.stat().st_size <= 50_000_000, "Укажите файл MP3 или M4A размером до 50 МБ.")
        token = os.environ.get("BOT_TOKEN") or getpass.getpass("Токен от BotFather (ввод скрыт): ")
        api = Telegram(token)
        user = api.call("getMe")
        print(f'Бот запущен: https://t.me/{user["username"]}', flush=True)
        bot = Bot(api, stories, Access(args.db), args.admin_id, user["username"], audio)
        if args.web_admin:
            from admin_web import serve

            with serve(args.db, args.admin_id[0], user["username"], Access):
                bot.run(web_admin=True)
        else:
            bot.run()
    except KeyboardInterrupt:
        print("\nБот остановлен.")
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
    except TelegramError as error:
        parser.exit(1, f"Telegram не подтвердил подключение (код {error.code}).\n")


if __name__ == "__main__":
    main()
