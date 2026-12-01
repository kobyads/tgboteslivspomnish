"use strict";

const view = document.querySelector("#view");
const crumb = document.querySelector("#crumb");
const toast = document.querySelector("#toast");
const nav = [...document.querySelectorAll("nav [data-section]")];
const names = {overview: "Обзор", users: "Пользователи", stories: "Личные истории", replies: "Ответы друзей"};
let request = 0;
let toastTimer;

const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[char]);
const date = (value) => value ? escape(String(value).slice(0, 16)) + " UTC" : "—";

function notice(text) {
  clearTimeout(toastTimer);
  toast.textContent = text;
  toast.hidden = false;
  toastTimer = setTimeout(() => { toast.hidden = true; }, 3600);
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Запрос не выполнен.");
  return data;
}

function head(title, description = "", action = "") {
  return `<div class="page-head"><div><h1>${escape(title)}</h1>${description ? `<p>${escape(description)}</p>` : ""}</div>${action}</div>`;
}

function empty(text) {
  return `<p class="empty">${escape(text)}</p>`;
}

function copyButton(link, label = "Скопировать ссылку", className = "subtle") {
  return `<button type="button" class="button ${className}" data-copy="${escape(link)}">${escape(label)}</button>`;
}

function pager(path, data, filters = {}) {
  const links = [];
  if (data.page > 0) links.push(["Назад", data.page - 1]);
  if (data.more) links.push(["Дальше", data.page + 1]);
  if (!links.length) return "";
  return `<nav class="pager" aria-label="Страницы">${links.map(([label, page]) => {
    const params = new URLSearchParams({...filters, page: String(page)});
    return `<a class="button subtle" href="#${path}?${escape(params)}">${label}</a>`;
  }).join("")}</nav>`;
}

function userTable(items) {
  if (!items.length) return empty("Пользователей пока нет.");
  return `<div class="table-wrap"><table><thead><tr><th>Пользователь</th><th>Telegram ID</th><th>Первый запуск</th></tr></thead><tbody>
    ${items.map((user) => `<tr>
      <td><a href="#/users/${user.user_id}">${escape(user.name || user.username || "Без имени")}</a>
        ${user.username ? `<span class="secondary">@${escape(user.username)}</span>` : ""}</td>
      <td class="mono">${user.user_id}</td><td class="mono">${user.first_start ? date(user.first_start) : "Нет записи"}</td>
    </tr>`).join("")}</tbody></table></div>`;
}

async function overview() {
  const [data, users] = await Promise.all([api("/api/overview"), api("/api/users")]);
  document.querySelector("#bot-handle").textContent = "@" + data.username;
  const tiles = [
    ["users", "Запускали бота", "/users"], ["stories", "Личные истории", "/stories"],
    ["replies", "Ответы друзей", "/replies"], ["tasks", "Открытые задания", "/stories"],
  ];
  return head("Админка бота", "", '<a class="button" href="#/stories/new">Создать историю</a>') +
    `<section class="hero"><div><h2>История Вани</h2><p>Общая история, которую можно отправить друзьям.</p></div>
    ${copyButton(data.pilot, "Скопировать ссылку", "on-hero")}</section>
    <div class="metrics">${tiles.map(([key, label, href]) => `<a class="metric" href="#${href}"><strong>${data.counts[key]}</strong><span>${label}</span></a>`).join("")}</div>
    <section class="panel"><div class="panel-head"><h2>Последние пользователи</h2><a class="button subtle" href="#/users">Все пользователи</a></div>
    ${userTable(users.items.slice(0, 5))}</section>`;
}

async function users(params) {
  const q = params.get("q") || "";
  const data = await api("/api/users?" + params);
  return head("Пользователи", "Кто открывал бота и что делал внутри.") +
    `<section class="panel"><div class="panel-head">
      <form class="search" data-form="search"><input aria-label="Найти пользователя" name="q" value="${escape(q)}" placeholder="Имя, @username или Telegram ID">
      <button class="button subtle">Найти</button>${q ? '<a href="#/users" class="button subtle">Сбросить</a>' : ""}</form>
    </div>${userTable(data.items)}${pager("/users", data, q ? {q} : {})}</section>`;
}

async function profile(uid, params) {
  const data = await api(`/api/users/${uid}?${params}`);
  const {user, events} = data;
  return '<a class="breadcrumb" href="#/users">Все пользователи</a>' +
    head(user.name || user.username || "Пользователь",
      `${user.username ? "@" + user.username + " · " : ""}Telegram ID ${user.user_id}`,
      `<a class="button" href="#/stories/new?user=${uid}">Создать историю</a>`) +
    `<section class="panel"><div class="panel-head"><div><h2>Действия и варианты ответов</h2>
      <p>Первый запуск · ${user.first_start ? date(user.first_start) : "Нет записи"}</p></div>
      <a class="button subtle" href="#/replies?user=${uid}">Сообщения Ване (${data.replies})</a></div>
    ${events.items.length ? `<div class="table-wrap"><table><thead><tr><th>Действие</th><th>Время</th></tr></thead><tbody>
      ${events.items.map((row) => `<tr><td>${escape(row.description)}</td><td class="mono">${date(row.occurred_at)}</td></tr>`).join("")}
      </tbody></table></div>` : empty("Действий пока нет.")}
    ${pager(`/users/${uid}`, events)}</section>`;
}

function recipient(state) {
  if (state.claimed_by) return `<span class="tag done">Доступ открыт</span><span class="secondary">${state.claimed_by}</span>`;
  if (state.intended_user) return `<span class="tag wait">Ожидает входа</span><span class="secondary">${state.intended_user}</span>`;
  return '<span class="tag wait">Ссылка не активирована</span>';
}

async function stories(params) {
  const data = await api("/api/stories?" + params);
  return head("Личные истории", "", '<a class="button" href="#/stories/new">Создать историю</a>') +
    `<section class="panel">${data.items.length ? `<div class="table-wrap"><table><thead><tr><th>История</th><th>Получатель</th><th>Задания</th></tr></thead>
    <tbody>${data.items.map((story) => `<tr><td><a href="#/stories/${escape(story.route)}">${escape(story.title)}</a></td><td>${recipient(story)}</td><td>${story.task_count}</td></tr>`).join("")}</tbody></table></div>`
    : empty("Личных историй пока нет.")}${pager("/stories", data)}</section>`;
}

function chapter() {
  const box = document.createElement("fieldset");
  box.className = "chapter form-grid";
  box.innerHTML = `<legend>Глава</legend>
    <label>Название главы<input name="chapter-title" maxlength="60" required></label>
    <label>Текст главы<textarea name="chapter-text" maxlength="2000" required></textarea></label>
    <div><button type="button" class="button subtle" data-action="remove-chapter">Убрать главу</button></div>`;
  return box;
}

function updateChapters(form) {
  const chapters = [...form.querySelectorAll(".chapter")];
  chapters.forEach((box, index) => {
    box.querySelector("legend").textContent = `Глава ${index + 1}`;
    box.querySelector("[data-action='remove-chapter']").hidden = chapters.length === 1;
  });
  form.querySelector("[data-action='add-chapter']").disabled = chapters.length >= 12;
}

function newStory(params) {
  const uid = params.get("user") || "";
  return '<a class="breadcrumb" href="#/stories">Личные истории</a>' + head("Создать личную историю") +
    `<section class="panel"><form class="form-grid" data-form="story">
      <div class="fields"><label>Название<input name="title" maxlength="70" required></label>
        <label>Telegram ID получателя<input name="recipient" inputmode="numeric" pattern="[0-9]{1,16}" value="${escape(uid)}"></label></div>
      <p class="muted">Если ID неизвестен, ссылка закрепится за первым аккаунтом, который её откроет.</p>
      <label>Вступление<textarea name="intro" maxlength="1500" required></textarea></label>
      <div data-chapters class="form-grid"></div>
      <div class="actions"><button type="button" class="button subtle" data-action="add-chapter">Добавить главу</button></div>
      <p data-error class="alert" role="alert" hidden></p>
      <div class="actions"><button class="button">Создать и получить ссылку</button><a class="button subtle" href="#/stories">Отмена</a></div>
    </form></section>`;
}

function taskStatus(task) {
  if (task.completed_at) return '<span class="tag done">Выполнено</span>';
  if (task.notified_at) return '<span class="tag">Отправлено</span>';
  return '<span class="tag wait">Ожидает отправки</span>';
}

async function storyPage(route, params) {
  const data = await api(`/api/stories/${route}?${params}`);
  return '<a class="breadcrumb" href="#/stories">Личные истории</a>' + head(data.story.title, "", copyButton(data.invite, "Скопировать приглашение")) +
    `<section class="panel"><div class="panel-head"><h2>История</h2>${recipient(data)}</div>
      <p class="muted">${escape(data.story.intro)}</p><ul>${data.story.cards.map((card) => `<li>${escape(card.title)}</li>`).join("")}</ul>
    </section>
    <section class="panel"><div class="panel-head"><h2>Задания</h2></div>
      ${data.tasks.items.length ? data.tasks.items.map((task) => `<article class="entry"><header>${taskStatus(task)}
        <span class="muted"> · ${task.due_at ? "до " + date(task.due_at) : "срок " + task.days + " дн."}</span></header>
        <p>${escape(task.body)}</p></article>`).join("") : empty("Заданий пока нет.")}
      ${pager(`/stories/${route}`, data.tasks)}
    </section>
    <section class="panel"><div class="panel-head"><h2>Добавить задание</h2></div>
      <form class="form-grid" data-form="task" data-route="${route}">
        <div class="fields"><label>От кого<input name="author" value="Ваня" maxlength="64" required></label>
          <label>Срок в днях<input name="days" type="number" min="1" max="365" value="14" required></label></div>
        <label>Задание<textarea name="body" maxlength="1800" required placeholder="Выбери тихое утро и сходи на рыбалку…"></textarea></label>
        <p data-error class="alert" role="alert" hidden></p><div><button class="button">Добавить задание</button></div>
      </form>
    </section>`;
}

async function replies(params) {
  const uid = params.get("user") || "";
  const data = await api("/api/replies?" + params);
  const backlink = uid ? `<a class="breadcrumb" href="#/users/${escape(uid)}">Карточка пользователя</a>` : "";
  return backlink + head(uid ? "Ответы пользователя" : "Ответы друзей") +
    `<section class="panel">${data.items.length ? data.items.map((item) => `<article class="entry">
      <header><span class="tag">${escape(item.kind)}</span> <time>${date(item.sent_at)}</time>
        <span class="secondary"><a href="#/users/${item.user_id}">${escape(item.sender)}</a> · ${item.user_id}</span></header>
      <p>${escape(item.reply)}</p></article>`).join("") : empty("Ответов пока нет.")}
      ${pager("/replies", data, uid ? {user: uid} : {})}</section>`;
}

async function render() {
  const current = ++request;
  const [path = "/", raw = ""] = (location.hash.slice(1) || "/").split("?", 2);
  const params = new URLSearchParams(raw);
  const section = path.split("/")[1] || "overview";
  crumb.textContent = names[section] || "Обзор";
  nav.forEach((link) => {
    if (link.dataset.section === section) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  view.setAttribute("aria-busy", "true");
  try {
    let html;
    if (path === "/") html = await overview();
    else if (path === "/users") html = await users(params);
    else if (path === "/stories") html = await stories(params);
    else if (path === "/stories/new") html = newStory(params);
    else if (path === "/replies") html = await replies(params);
    else if (/^\/users\/[0-9]{1,16}$/.test(path)) html = await profile(path.split("/")[2], params);
    else if (/^\/stories\/story-[0-9a-f]{16}$/.test(path)) html = await storyPage(path.split("/")[2], params);
    else html = head("Страница не найдена", "", '<a class="button" href="#/">На обзор</a>');
    if (current !== request) return;
    view.innerHTML = html;
    const form = view.querySelector('[data-form="story"]');
    if (form) {
      form.querySelector("[data-chapters]").append(chapter());
      updateChapters(form);
    }
  } catch (error) {
    if (current === request) view.innerHTML = head("Не удалось загрузить страницу") + `<p class="alert">${escape(error.message)}</p>`;
  } finally {
    if (current === request) view.setAttribute("aria-busy", "false");
  }
}

view.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.copy) {
    try {
      await navigator.clipboard.writeText(button.dataset.copy);
      notice("Ссылка скопирована.");
    } catch {
      window.prompt("Скопируй ссылку", button.dataset.copy);
    }
    return;
  }
  const form = button.closest('[data-form="story"]');
  if (!form) return;
  if (button.dataset.action === "add-chapter") {
    const box = chapter();
    form.querySelector("[data-chapters]").append(box);
    box.querySelector("input").focus();
  } else if (button.dataset.action === "remove-chapter") {
    button.closest(".chapter").remove();
  }
  updateChapters(form);
});

view.addEventListener("submit", async (event) => {
  const form = event.target;
  const kind = form.dataset.form;
  if (!kind) return;
  event.preventDefault();
  const values = Object.fromEntries(new FormData(form));
  if (kind === "search") {
    const q = new URLSearchParams({q: values.q.trim()});
    const next = "#/users?" + q;
    if (location.hash === next) render();
    else location.hash = next;
    return;
  }
  const errorBox = form.querySelector("[data-error]");
  const submit = form.querySelector("button:not([type]),button[type='submit']");
  errorBox.hidden = true;
  submit.disabled = true;
  try {
    if (kind === "story") {
      const cards = [...form.querySelectorAll(".chapter")].map((box) => ({
        title: box.querySelector("[name='chapter-title']").value,
        text: box.querySelector("[name='chapter-text']").value,
      }));
      const result = await api("/api/stories", {title: values.title, intro: values.intro, recipient: values.recipient, cards});
      notice("История создана.");
      location.hash = "#/stories/" + result.route;
    } else {
      const result = await api(`/api/stories/${form.dataset.route}/tasks`, values);
      notice(result.has_recipient ? "Задание в очереди на отправку." : "Задание уйдёт, когда получатель откроет историю.");
      await render();
    }
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  } finally {
    submit.disabled = false;
  }
});

document.querySelector("#refresh").addEventListener("click", () => {
  if (view.querySelector('form[data-form="story"], form[data-form="task"] textarea:not(:placeholder-shown)') &&
      !window.confirm("Обновить страницу и сбросить незаполненную форму?")) return;
  render();
});
window.addEventListener("hashchange", () => { render(); });
render();
