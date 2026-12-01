"""Общая история Вани и личные ответы на неё."""

import re


TRACK_TITLE = "10М ОТ ДОМА"
TRACK_ARTIST = "LOVV66"
TRACK_URL = "https://www.youtube.com/watch?v=Kxd1VhNB7pI"
CALLBACK = re.compile(r"pilot:([a-z-]+)(?::([0-9]{1,6}))?\Z")

INTRO = (
    "У кого-то я до сих пор тот Ваня, который опять что-то делает — смотря в какой момент мы общались. "
    "Кто-то вспомнит, что я постоянно улыбаюсь, весёлый и лёгок на подъём. "
    "Кто-то — что моё «сделаю потом» могло жить своей жизнью.\n\n"
    "А мне интересно, что ты вспомнил первым, когда увидел моё имя."
)
IDEA_INTRO = (
    "Если я говорю «давай как-нибудь выберемся», у этого плана есть все шансы остаться в переписке. "
    "Поэтому предлагаю сразу выбрать, как именно. Даже если я сегодня никуда не еду, ты вполне можешь."
)
IDEAS = (
    ("Хочу тишины", "Рыбалка", "Выбери утро и возьми термос. Если ничего не поймаешь, "
     "у тебя всё равно было утро, в которое от тебя никто ничего не хотел."),
    ("Хочу движухи", "Каток, сноуборд или серфинг", "Посмотри, что есть рядом и когда туда удобно выбраться. "
     "На катке первые два круга можно держаться за бортик с видом человека, который так и планировал."),
    ("Хочу куда-то, но без подвига", "Выставка или кино", "Найди выставку на этой неделе или выбери сеанс. "
     "На выставке найди работу, которую повесил бы у себя. Даже если она вообще не влезет."),
    ("Хочу просто выйти", "Прогулка без маршрута", "Выйди на полчаса и сними что-нибудь, мимо чего обычно проходишь. "
     "Я бы вернулся с сотней фоток природы. Тебе хватит одной."),
    ("Хочу вечер с друзьями", "Бич-клаб или что-нибудь рядом", "Если рядом есть бич-клаб — вот тебе план. "
     "Если нет, подойдёт место, где можно сесть с друзьями и за полчаса перейти от «как дела?» к обсуждению девушек."),
    ("Хочу собрать своих", "Компьютерный клуб или покер", "Напиши в чат «Кто свободен в пятницу?» "
     "Если сборы займут дольше самой игры, всё идёт по плану."),
    ("Хочу нормально поесть", "Рестик из списка «как-нибудь»", "Открой карту и найди тот рестик, "
     "мимо которого всё время проходишь. Закажи что-нибудь, чего обычно не берёшь."),
    ("Хочу сменить картинку", "Поездка", "Выбери соседний город на один день. "
     "А если тянет дальше, найди на карте страну, в которой тебе было бы интересно провести выходные. "
     "На сегодня можно просто сохранить место."),
)
JOKES = (
    ("Фотографировать", "Напрашивается, да. Фотограф из меня был так себе. "
     "Я всё ещё тренируюсь, и меня теперь иногда даже хвалят. Сам пока привыкаю."),
    ("Уделять внимание", "Если тебе иногда казалось, что я выпал из общения, понимаю. Мог бы и сам написать первым."),
    ("Быстро отвечать", "Да, иногда мой игнор мог тебя бесить. У меня до сих пор есть талант прочитать сообщение, "
     "подумать «отвечу потом» и искренне удивиться, куда делось это «потом»."),
)
REPLIES = {
    "feedback": ("Первое воспоминание", "Сообщение увижу только я.", "Спасибо, что рассказал. Мне правда интересно, каким ты меня запомнил.", "ideas"),
    "memory": ("Знакомство", "Напиши ответом на это сообщение. Сообщение увижу только я.",
               "О, ты это помнишь. Мне правда приятно. Прикинь, всё с этого и началось.", "track"),
    "song": ("Трек", "Кидай название или ссылку ответом на это сообщение. Сообщение увижу только я.",
             "Трек у меня. Теперь интересно послушать, какой я у тебя в наушниках.", "ending"),
}
GOODBYE = "Договорились. Если выберешься — кайф. Если просто сохранишь на потом, тут я тебя понимаю."


def key(label, action, number=None):
    value = f"pilot:{action}" if number is None else f"pilot:{action}:{number}"
    return {"text": label, "callback_data": value}


class Pilot:
    def __init__(self, bot, db, owner, telegram_error, audio=None):
        self.bot = bot
        self.db = db
        self.owner = owner
        self.telegram_error = telegram_error
        self.audio = audio
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS pilot_idea_seen (
                user_id INTEGER NOT NULL,
                idea_id INTEGER NOT NULL,
                PRIMARY KEY (user_id, idea_id)
            );
            CREATE TABLE IF NOT EXISTS pilot_idea_saved (
                user_id INTEGER PRIMARY KEY,
                idea_id INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pilot_prompts (
                user_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                owner_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                PRIMARY KEY (user_id, message_id)
            );
            CREATE TABLE IF NOT EXISTS pilot_replies (
                id INTEGER PRIMARY KEY,
                owner_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                sender TEXT NOT NULL,
                kind TEXT NOT NULL,
                reply TEXT NOT NULL,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS pilot_inbox_by_owner ON pilot_replies (owner_id, id);
        """)

    def intro(self, user, message=None):
        self.bot.show(user, f"Если вспомнишь\n\n{INTRO}", [
            [key("Написать Ване", "feedback"), key("Дальше", "ideas")],
        ], message)
        return "Открыл историю Вани"

    def open(self, user, action, message):
        if action == "ideas":
            rows = [[key(idea[0], "idea", index)] for index, idea in enumerate(IDEAS)]
            rows.append([key("Дальше", "aside")])
            self.bot.show(user, f"Чем меня можно вытащить из дома\n\n{IDEA_INTRO}", rows, message)
        elif action == "aside":
            rows = [[key(label, "joke", index)] for index, (label, _) in enumerate(JOKES)]
            rows.append([key("Пропустить", "skip-joke")])
            self.bot.show(user, "Мимо\n\nКак думаешь, что у меня получалось нелепее всего?", rows, message)
        elif action == "secret":
            self.bot.show(user, "Только мы знаем это\n\nНаше знакомство началось в интернете. "
                          "Помнишь как? Можно написать, где мы пересеклись или о чём заговорили. Хоть одним словом.", [
                              [key("Рассказать Ване", "memory"), key("Пропустить", "skip-memory")],
                          ], message)
        elif action == "track":
            self.track(user)
        elif action == "ending":
            self.bot.show(user, "Напоследок\n\nЯ часто откладываю дела на потом. Но если тебе нужна помощь, "
                          "скажи. Если могу помочь, помогу.\n\nИ да, сейчас, возможно, будет немного кринжово. "
                          "Давай хотя бы одно «как-нибудь» превратим во что-нибудь конкретное.", [
                              [key("Выбрать, чем мне заняться", "final")],
                              [key("На сегодня хватит", "close")],
                          ], message)
        elif action == "close":
            self.bot.show(user, "Спасибо, что заглянул. Увидимся, если вспомнишь.", [], message)
        return {
            "ideas": "Открыл список идей Вани",
            "aside": "Открыл главу «Мимо»",
            "secret": "Открыл главу «Только мы знаем это»",
            "track": "Открыл главу «Включи по дороге»",
            "ending": "Открыл главу «Напоследок»",
            "close": "Нажал «На сегодня хватит»",
        }[action]

    def track(self, user):
        text = f"Включи по дороге\n\nМой трек для этой истории — «{TRACK_TITLE}» — {TRACK_ARTIST}. "
        text += ("А какой трек у тебя ассоциируется со мной? Кидай название или ссылку. "
                 "Если это что-то кринжовое, мне теперь ещё интереснее.")
        rows = [[key("Прислать свой", "song"), key("Дальше", "ending")]]
        if self.audio:
            try:
                self.bot.api.call("sendAudio", chat_id=user, title=TRACK_TITLE, performer=TRACK_ARTIST,
                                  caption=text, reply_markup={"inline_keyboard": rows},
                                  protect_content=True, upload=("audio", self.audio))
                return
            except self.telegram_error:
                pass
            except OSError:
                pass
        self.bot.show(user, f"{text}\n\n{TRACK_URL}", rows)

    def idea(self, user, idea_id, final=False, message=None):
        _, title, body = IDEAS[idea_id]
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO pilot_idea_seen VALUES (?, ?)", (user, idea_id))
        actions = ("save-final", "other-final") if final else ("save-idea", "other-idea")
        rows = [[key("Заберу идею", actions[0], idea_id), key("Дай другую", actions[1])]]
        rows.append([key("На сегодня хватит" if final else "Дальше", "close" if final else "aside")])
        self.bot.show(user, f"{title}\n\n{body}", rows, message)

    def next_idea(self, user, final, message, *, prefer_saved=False):
        if prefer_saved:
            saved = self.db.execute(
                "SELECT idea_id FROM pilot_idea_saved WHERE user_id = ?", (user,),
            ).fetchone()
            if saved is not None and 0 <= saved[0] < len(IDEAS):
                self.idea(user, saved[0], final, message)
                return
        seen = {row[0] for row in self.db.execute(
            "SELECT idea_id FROM pilot_idea_seen WHERE user_id = ?", (user,),
        )}
        unseen = next((index for index in range(len(IDEAS)) if index not in seen), None)
        if unseen is not None:
            self.idea(user, unseen, final, message)
            return
        if prefer_saved:
            with self.db:
                self.db.execute("DELETE FROM pilot_idea_seen WHERE user_id = ?", (user,))
            self.idea(user, 0, final, message)
            return
        self.bot.show(user, "На сегодня показал все идеи. Можно ещё раз пройтись по списку.", [
            [key("Показать идеи заново", "reset-final" if final else "reset-idea")],
            [key("На сегодня хватит" if final else "Дальше", "close" if final else "aside")],
        ], message)

    def prompt(self, user, kind):
        if self.owner is None:
            self.bot.show(user, "Ответы Ване пока недоступны.", [[key("Дальше", REPLIES[kind][3])]])
            return
        result = self.bot.api.call(
            "sendMessage", chat_id=user, text=REPLIES[kind][1], reply_markup={"force_reply": True},
            protect_content=True,
        )
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO pilot_prompts VALUES (?, ?, ?, ?)",
                            (user, result["message_id"], self.owner, kind))

    def receive(self, message):
        sender = message["from"]
        uid = sender["id"]
        ref = (message.get("reply_to_message") or {}).get("message_id")
        if ref is None:
            return False
        header = self.db.execute("""
            SELECT owner_id, kind FROM pilot_prompts WHERE user_id = ? AND message_id = ?
        """, (uid, ref)).fetchone()
        if header is None:
            return False
        owner_id, kind = header
        if not self.owner or owner_id != self.owner:
            self.bot.show(uid, "Ответы Ване сейчас недоступны.", [[key("Дальше", REPLIES[kind][3])]])
            return True
        reply = (message.get("text") or "").strip()
        if not reply or len(reply.encode("utf-16-le")) // 2 > 1800:
            self.bot.show(uid, "Напиши до 1800 символов ответом на сообщение с вопросом.", [])
            return True
        name = " ".join((sender.get("first_name") or "").split())[:64]
        username = (sender.get("username") or "")[:32]
        label = f"{name or 'Без имени'}" + (f" · @{username}" if username else "")
        with self.db:
            self.db.execute("INSERT INTO pilot_replies (owner_id, user_id, sender, kind, reply) VALUES (?, ?, ?, ?, ?)",
                            (owner_id, uid, label, kind, reply))
            self.db.execute("DELETE FROM pilot_prompts WHERE user_id = ? AND message_id = ?", (uid, ref))
        self.bot.show(uid, REPLIES[kind][2], [[key("Дальше", REPLIES[kind][3])]])
        return True

    def inbox(self, user, page, message):
        items = self.db.execute("""
            SELECT sender, user_id, kind, reply, sent_at FROM pilot_replies
            WHERE owner_id = ? ORDER BY id DESC LIMIT 2 OFFSET ?
        """, (user, page)).fetchall()
        text = f"Ответы на историю Вани · {page + 1}"
        if items:
            sender, sender_id, kind, reply, date = items[0]
            text += f"\n\n{REPLIES[kind][0]}\n{sender} · {sender_id}\n{date[:16]} UTC\n\n{reply}"
        else:
            text += "\n\nОтветов пока нет."
        pager = []
        if page:
            pager.append(key("← Предыдущий", "inbox", page - 1))
        if len(items) > 1 and page < 999999:
            pager.append(key("Следующий →", "inbox", page + 1))
        rows = [pager] if pager else []
        rows.append([{"text": "← Админка", "callback_data": "admin:list:0"}])
        self.bot.show(user, text, rows, message, preview=False)

    def callback(self, query, user, data, message):
        match = CALLBACK.fullmatch(data)
        if not match:
            self.bot.ack(query)
            return
        action, raw = match.groups()
        if action == "inbox" and user != self.owner:
            self.bot.ack(query, text="Ответы недоступны.")
            return
        self.bot.ack(query)
        number = int(raw) if raw is not None else -1
        if action == "inbox" and number >= 0:
            self.inbox(user, number, message)
        elif action in REPLIES:
            self.prompt(user, action)
            return f'Открыл форму ответа · {REPLIES[action][0]}'
        elif action in ("skip-joke", "skip-memory"):
            self.open(user, "secret" if action == "skip-joke" else "track", message)
            return "Пропустил вопрос в «Мимо»" if action == "skip-joke" else "Пропустил вопрос о знакомстве"
        elif action in ("ideas", "aside", "secret", "track", "ending", "close"):
            return self.open(user, action, message)
        elif action == "joke" and 0 <= number < len(JOKES):
            self.bot.show(user, JOKES[number][1], [[key("Дальше", "secret")]], message)
            return f'Ответил «{JOKES[number][0]}» · Мимо'
        elif action == "idea" and 0 <= number < len(IDEAS):
            self.idea(user, number, message=message)
            return f'Открыл идею «{IDEAS[number][1]}»'
        elif action in ("save-idea", "save-final") and 0 <= number < len(IDEAS):
            with self.db:
                self.db.execute("""
                    INSERT INTO pilot_idea_saved VALUES (?, ?)
                    ON CONFLICT (user_id) DO UPDATE SET idea_id = excluded.idea_id
                """, (user, number))
            rows = [] if action == "save-final" else [[key("Дальше", "aside")]]
            self.bot.show(user, GOODBYE, rows)
            return f'Нажал «Заберу идею» · {IDEAS[number][1]}'
        elif action in ("final", "other-idea", "other-final", "reset-idea", "reset-final"):
            if action.startswith("reset-"):
                with self.db:
                    self.db.execute("DELETE FROM pilot_idea_seen WHERE user_id = ?", (user,))
            final = action in ("final", "other-final", "reset-final")
            self.next_idea(user, final, message, prefer_saved=action == "final")
            return {"final": "Выбрал занятие в финале", "other-idea": "Нажал «Дай другую»",
                    "other-final": "Нажал «Дай другую» в финале",
                    "reset-idea": "Начал просмотр идей заново",
                    "reset-final": "Начал просмотр идей заново в финале"}[action]
