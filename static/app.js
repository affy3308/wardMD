"use strict";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const storage = {
  get(key) { try { return JSON.parse(localStorage.getItem(key) || "[]"); } catch { return []; } },
  set(key, value) { localStorage.setItem(key, JSON.stringify(value)); },
};
const state = {
  period: "year", scope: "all", month: "", selectedTypes: [], selectedSources: [], excludedSources: [], selectedTags: [], q: "", page: 1, pageSize: 40,
  total: 0, articles: [], read: new Set(storage.get("wardmd:read")), favorites: new Set(storage.get("wardmd:fav")),
  favoritesOnly: false, loading: false, summary: "", status: null, sources: [],
};
let searchTimer;
let toastTimer;
let articlesRequest = 0;

function escapeText(value) { return String(value ?? ""); }
function showToast(message, error = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("error", error);
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 4200);
}
async function api(url, options = {}) {
  const response = await fetch(url, { headers: { "Content-Type": "application/json", ...(options.headers || {}) }, ...options });
  if (response.status === 401) { window.location.href = "/login"; throw new Error("Требуется вход"); }
  let data = {};
  try { data = await response.json(); } catch { data = {}; }
  if (!response.ok) throw new Error(data.detail || `Ошибка ${response.status}`);
  return data;
}
function formatDate(value) {
  const date = new Date(value);
  return new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}
function formatRun(value) {
  if (!value) return "Обновление ещё не выполнялось";
  return `${formatDate(value)} · ${value}`;
}
function saveSets() {
  storage.set("wardmd:read", [...state.read]);
  storage.set("wardmd:fav", [...state.favorites]);
}
function updateReadCount() {
  $("#read-count").textContent = state.read.size;
  const disabled = state.loading;
  $("#summarize-button").disabled = disabled;
  $("#mobile-summarize").disabled = disabled;
  $("#summarize-button").textContent = "Открыть дайджест";
  $("#mobile-digest").hidden = false;
}
function setRead(id, value) {
  if (value) state.read.add(id); else state.read.delete(id);
  saveSets();
  const article = $(`article[data-id="${id}"]`);
  article?.classList.toggle("read", value);
  const tags = article?.querySelector(".article-tags");
  let badge = tags?.querySelector(".read-badge");
  if (value && tags && !badge) {
    badge = document.createElement("span"); badge.className = "read-badge"; badge.textContent = "ПРОЧИТАНО"; tags.append(badge);
  } else if (!value) badge?.remove();
  updateReadCount();
}
function toggleFavorite(id, button) {
  if (state.favorites.has(id)) state.favorites.delete(id); else state.favorites.add(id);
  saveSets();
  button.classList.toggle("active", state.favorites.has(id));
  button.setAttribute("aria-pressed", String(state.favorites.has(id)));
  if (state.favoritesOnly) loadArticles();
}
function commentsElement(article) {
  if (!Number(article.comment_count)) return null;
  const details = document.createElement("details");
  details.className = "article-comments";
  const summary = document.createElement("summary");
  const label = document.createElement("span"); label.textContent = `Комментарии · ${article.comment_count}`;
  const limit = document.createElement("small"); limit.textContent = "последние 10";
  summary.append(label, limit);
  const body = document.createElement("div"); body.className = "comments-list";
  details.append(summary, body);
  details.addEventListener("toggle", async () => {
    if (!details.open || details.dataset.loaded) return;
    const loading = document.createElement("p"); loading.className = "comments-status"; loading.textContent = "Загружаем комментарии…";
    body.replaceChildren(loading);
    try {
      const data = await api(`/api/articles/${article.id}/comments`);
      const fragment = document.createDocumentFragment();
      data.items.forEach((comment) => {
        const item = document.createElement("div"); item.className = "comment-item";
        const header = document.createElement("div"); header.className = "comment-meta";
        const author = document.createElement("strong"); author.textContent = comment.author_name || "Без имени";
        header.append(author);
        if (comment.published_at) {
          const date = document.createElement("time"); date.dateTime = comment.published_at; date.textContent = formatDate(comment.published_at);
          header.append(date);
        }
        if (comment.url) {
          const link = document.createElement("a"); link.href = comment.url; link.target = "_blank"; link.rel = "noopener"; link.textContent = "Оригинал ↗";
          header.append(link);
        }
        const text = document.createElement("p"); text.className = "comment-text"; text.textContent = comment.text;
        item.append(header, text); fragment.append(item);
      });
      if (!data.items.length) {
        const empty = document.createElement("p"); empty.className = "comments-status"; empty.textContent = "Комментарии ещё не загружены.";
        fragment.append(empty);
      }
      body.replaceChildren(fragment);
      label.textContent = `Комментарии · ${data.count}`;
      details.dataset.loaded = "true";
    } catch (error) {
      const message = document.createElement("p"); message.className = "comments-status error"; message.textContent = error.message;
      body.replaceChildren(message);
    }
  });
  return details;
}
function articleElement(article) {
  const node = document.createElement("article");
  node.className = `article${state.read.has(article.id) ? " read" : ""}`;
  node.dataset.id = article.id;
  const retro = article.tags.includes("ретро_и_хобби");
  const top = document.createElement("div"); top.className = "article-top";
  const kind = document.createElement("span");
  kind.className = `content-kind ${retro ? "hobby" : article.content_type}`;
  kind.textContent = retro ? "Ретро / хобби" : article.content_type === "ux" ? "Опыт / UX" : "Индустрия / железо";
  const source = document.createElement("button"); source.type = "button"; source.className = "source-filter";
  source.textContent = article.source; source.title = `Добавить или убрать источник: ${article.source}`;
  source.dataset.source = article.source;
  source.setAttribute("aria-pressed", String(state.selectedSources.includes(article.source)));
  source.addEventListener("click", () => toggleSource(article.source));
  const date = document.createElement("time"); date.className = "article-date"; date.dateTime = article.published_at; date.textContent = formatDate(article.published_at);
  top.append(kind);
  if (article.scope === "international") {
    const country = document.createElement("span"); country.className = "country-badge"; country.textContent = article.country || "INT";
    const translation = document.createElement("span");
    translation.className = `translation-badge ${article.translation_status}`;
    translation.textContent = article.translation_status === "translated" ? "НА РУССКОМ" : article.translation_status === "failed" ? "ОШИБКА ПЕРЕВОДА" : "ПЕРЕВОД ОЖИДАЕТСЯ";
    top.append(country, translation);
  }
  top.append(source, date);
  const title = document.createElement("h2");
  const titleLink = document.createElement("a"); titleLink.href = article.url; titleLink.target = "_blank"; titleLink.rel = "noopener"; titleLink.textContent = article.title_ru || article.title;
  titleLink.addEventListener("click", () => setRead(article.id, true));
  title.append(titleLink);
  const originalTitle = document.createElement("p"); originalTitle.className = "original-title"; originalTitle.hidden = !article.title_ru || article.title_ru === article.title; originalTitle.textContent = article.title;
  const summary = document.createElement("p"); summary.className = "article-summary"; summary.textContent = article.summary_ru || article.summary || "Анонс не предоставлен источником.";
  const tags = document.createElement("div"); tags.className = "article-tags";
  article.tags.forEach((tag) => { const item = document.createElement("span"); item.textContent = `#${tag}`; tags.append(item); });
  if (state.read.has(article.id)) { const badge = document.createElement("span"); badge.className = "read-badge"; badge.textContent = "ПРОЧИТАНО"; tags.append(badge); }
  const actions = document.createElement("div"); actions.className = "article-actions";
  const original = document.createElement("a"); original.className = "button"; original.href = article.url; original.target = "_blank"; original.rel = "noopener"; original.textContent = "Оригинал ↗";
  original.addEventListener("click", () => setRead(article.id, true));
  const favorite = document.createElement("button"); favorite.type = "button"; favorite.className = `button favorite-button${state.favorites.has(article.id) ? " active" : ""}`;
  favorite.textContent = state.favorites.has(article.id) ? "★ В избранном" : "☆ В избранное";
  favorite.setAttribute("aria-pressed", String(state.favorites.has(article.id)));
  favorite.addEventListener("click", () => { toggleFavorite(article.id, favorite); favorite.textContent = state.favorites.has(article.id) ? "★ В избранном" : "☆ В избранное"; });
  actions.append(original, favorite);
  node.append(top, title, originalTitle, summary, tags, actions);
  const comments = commentsElement(article);
  if (comments) node.append(comments);
  return node;
}
function renderArticles() {
  const container = $("#articles"); container.replaceChildren();
  state.articles.forEach((article) => container.append(articleElement(article)));
  $("#empty-state").hidden = state.articles.length !== 0;
  $("#feed-count").textContent = `${state.total} материалов`;
  const pages = Math.max(1, Math.ceil(state.total / state.pageSize));
  $("#page-label").textContent = `Страница ${state.page} из ${pages}`;
  $("#prev-page").disabled = state.page <= 1 || state.loading;
  $("#next-page").disabled = state.page >= pages || state.loading;
}
function renderLoading() {
  const container = $("#articles"); container.replaceChildren();
  for (let i = 0; i < 5; i += 1) {
    const item = document.createElement("div"); item.className = "article";
    const line = document.createElement("p"); line.textContent = "Загружаем материалы…"; line.style.color = "var(--muted)";
    item.append(line); container.append(item);
  }
}
function syncFilterButtons() {
  [["type", state.selectedTypes], ["tag", state.selectedTags]].forEach(([kind, selected]) => {
    $$(`#${kind}-filter button`).forEach((button) => {
      const value = button.dataset[kind];
      const active = value ? selected.includes(value) : selected.length === 0;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
  });
  $$(".source-filter").forEach((button) => {
    if (button.dataset.source) button.setAttribute("aria-pressed", String(state.selectedSources.includes(button.dataset.source)));
  });
  const selection = [];
  if (state.selectedSources.length) selection.push(`Выбрано: ${state.selectedSources.length}`);
  if (state.excludedSources.length) selection.push(`исключено: ${state.excludedSources.length}`);
  $("#sources-selection").textContent = selection.join(" · ") || "Все источники";
}
function toggleSource(source) {
  const index = state.selectedSources.indexOf(source);
  if (index >= 0) state.selectedSources.splice(index, 1);
  else {
    state.selectedSources.push(source);
    state.excludedSources = state.excludedSources.filter((item) => item !== source);
  }
  state.page = 1;
  syncFilterButtons(); renderSources(); updateActiveFilter(); loadArticles();
}
function toggleSourceExclusion(source) {
  const index = state.excludedSources.indexOf(source);
  state.selectedSources = state.selectedSources.filter((item) => item !== source);
  if (index >= 0) state.excludedSources.splice(index, 1); else state.excludedSources.push(source);
  state.page = 1;
  syncFilterButtons(); renderSources(); updateActiveFilter(); loadArticles();
}
function clearSelectedSources() {
  state.selectedSources = []; state.excludedSources = []; state.page = 1;
  syncFilterButtons(); renderSources(); updateActiveFilter(); loadArticles();
}
function queryString() {
  const params = new URLSearchParams({ period: state.period, scope: state.scope, q: state.q, page: state.page });
  state.selectedTypes.forEach((value) => params.append("content_type", value));
  state.selectedSources.forEach((value) => params.append("source", value));
  state.excludedSources.forEach((value) => params.append("exclude_source", value));
  state.selectedTags.forEach((value) => params.append("tag", value));
  if (state.period === "month" && state.month) params.set("month", state.month);
  if (state.favoritesOnly) params.set("favorite_ids", [...state.favorites].join(","));
  return params;
}
async function loadArticles() {
  const request = ++articlesRequest;
  if (state.favoritesOnly && state.favorites.size === 0) {
    state.articles = []; state.total = 0; state.loading = false; renderArticles(); updateReadCount(); return;
  }
  state.loading = true; renderLoading(); updateReadCount();
  try {
    const data = await api(`/api/articles?${queryString()}`);
    if (request !== articlesRequest) return;
    state.articles = data.items; state.total = data.total; state.page = data.page;
    renderArticles();
  } catch (error) {
    if (request !== articlesRequest) return;
    state.articles = []; state.total = 0; renderArticles(); showToast(error.message, true);
  } finally {
    if (request === articlesRequest) { state.loading = false; updateReadCount(); }
  }
}
function updateActiveFilter() {
  const parts = [];
  if (state.q) parts.push(`Поиск: ${state.q}`);
  if (state.selectedSources.length) parts.push(`Источники: ${state.selectedSources.join(", ")}`);
  if (state.excludedSources.length) parts.push(`Исключено: ${state.excludedSources.join(", ")}`);
  if (state.selectedTypes.length) {
    const labels = { industry: "Индустрия и железо", ux: "Опыт людей и UX", hobby: "Ретро / хобби" };
    parts.push(`Типы: ${state.selectedTypes.map((value) => labels[value]).join(", ")}`);
  }
  if (state.selectedTags.length) parts.push(state.selectedTags.map((value) => `#${value}`).join(" "));
  if (state.favoritesOnly) parts.push("Только избранное");
  const node = $("#active-filter"); node.hidden = parts.length === 0; node.textContent = parts.join(" · ");
}
function resetFilters() {
  state.period = "year"; state.month = ""; state.selectedTypes = []; state.selectedSources = []; state.excludedSources = []; state.selectedTags = []; state.q = ""; state.page = 1; state.favoritesOnly = false;
  $("#search-input").value = ""; $("#month-input").value = ""; $("#month-input").hidden = true; $("#favorites-only").checked = false;
  $$("#period-filter button").forEach((button) => button.classList.toggle("active", button.dataset.period === "year"));
  syncFilterButtons(); renderSources();
  updateActiveFilter(); loadArticles(); loadStatus();
}
async function loadStatus() {
  try {
    const data = await api("/api/status"); state.status = data;
    $("#logout-form").hidden = data.public_access;
    $("#total-count").textContent = data.articles;
    $("#today-count").textContent = data.today;
    $("#all-count").textContent = data.articles ?? 0;
    $("#russia-count").textContent = data.russia ?? 0;
    $("#international-count").textContent = data.international ?? 0;
    $("#live-label").textContent = data.running ? "СБОР ДАННЫХ" : "БАЗА АКТУАЛЬНА";
    $(".live-badge").classList.toggle("busy", data.running);
    const last = data.last_run;
    $("#update-line").textContent = data.running
      ? `Идёт ${data.running_mode === "backfill" ? "первичный архивный сбор" : "обновление"} · новые материалы появятся автоматически`
      : last ? `Последнее обновление: ${formatDate(last.finished_at || last.started_at)} · ${last.message}` : "База готова к первому сбору";
    $("#refresh-button").disabled = data.running;
    $("#ai-warning").hidden = data.ai_configured;
    $("#telegram-label").textContent = !data.telegram.configured ? "Токен не настроен" : data.telegram.chat_ready ? "Дайджесты будут приходить в чат" : "Нажмите Start в боте";
    $("#bot-link").href = data.telegram.bot_url;
    const scopedSources = data.sources.filter((source) => state.scope === "all" || (source.scope || "russia") === state.scope);
    const visibleSources = scopedSources.slice(0, 8);
    $("#source-total").textContent = `${visibleSources.length} из ${data.configured_sources?.[state.scope] ?? scopedSources.length}`;
    const sources = $("#source-list"); sources.replaceChildren();
    visibleSources.forEach((source) => {
      const row = document.createElement("button"); row.type = "button"; row.className = "source-row source-filter";
      row.title = `Добавить или убрать источник: ${source.source}`; row.dataset.source = source.source;
      row.setAttribute("aria-pressed", String(state.selectedSources.includes(source.source)));
      row.addEventListener("click", () => toggleSource(source.source));
      const name = document.createElement("span"); name.textContent = source.source;
      const count = document.createElement("b"); count.textContent = source.count;
      row.append(name, count); sources.append(row);
    });
    if (!scopedSources.length) { const empty = document.createElement("p"); empty.textContent = "Источники появятся после первого сбора."; empty.className = "source-row"; sources.append(empty); }
    updateReadCount();
    if (data.running) setTimeout(() => { loadStatus(); loadArticles(); }, 15000);
  } catch (error) { $("#update-line").textContent = error.message; }
}
function renderSources() {
  const query = $("#sources-search").value.trim().toLowerCase();
  const items = state.sources.filter((source) => [source.name, source.country, source.kind_label, source.scope]
    .join(" ").toLowerCase().includes(query));
  const catalog = $("#sources-catalog");
  catalog.replaceChildren();
  $("#sources-dialog-count").textContent = `${items.length} из ${state.sources.length}`;
  items.forEach((source) => {
    const row = document.createElement("div");
    row.className = "source-catalog-row";
    const label = document.createElement("label");
    label.className = "source-catalog-select";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = state.selectedSources.includes(source.name);
    checkbox.setAttribute("aria-label", `Выбрать источник ${source.name}`);
    checkbox.addEventListener("change", () => toggleSource(source.name));
    const main = document.createElement("span");
    main.className = "source-catalog-main";
    const name = document.createElement("strong");
    name.textContent = source.name;
    const meta = document.createElement("small");
    const geography = source.scope === "russia" ? "Россия" : "Другие страны";
    meta.textContent = `${geography} · ${source.kind_label} · ${source.country}`;
    main.append(name, meta);
    label.append(checkbox, main);
    const actions = document.createElement("div");
    actions.className = "source-catalog-actions";
    const count = document.createElement("a");
    count.className = "source-catalog-count";
    count.href = source.url;
    count.target = "_blank";
    count.rel = "noopener";
    count.textContent = `${source.count} материалов`;
    count.setAttribute("aria-label", `${source.name}: открыть сайт источника`);
    const excluded = state.excludedSources.includes(source.name);
    const exclude = document.createElement("button");
    exclude.type = "button";
    exclude.className = "source-catalog-exclude";
    exclude.textContent = excluded ? "Вернуть" : "Исключить";
    exclude.setAttribute("aria-pressed", String(excluded));
    exclude.setAttribute("aria-label", `${excluded ? "Вернуть" : "Исключить"} источник ${source.name}`);
    exclude.addEventListener("click", () => toggleSourceExclusion(source.name));
    actions.append(count, exclude);
    row.classList.toggle("excluded", excluded);
    row.append(label, actions);
    catalog.append(row);
  });
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "sources-empty";
    empty.textContent = "По этому запросу источники не найдены.";
    catalog.append(empty);
  }
}
async function loadSources() {
  $("#sources-dialog-count").textContent = "Загрузка…";
  try {
    const data = await api("/api/sources");
    state.sources = data.items;
    renderSources();
  } catch (error) {
    $("#sources-dialog-count").textContent = "Ошибка загрузки";
    showToast(error.message, true);
  }
}
function syncDialogLock() {
  document.body.classList.toggle("dialog-open", Boolean(document.querySelector("dialog[open]")));
}
function openDialog(dialog) {
  dialog.showModal(); syncDialogLock();
}
function openSources() {
  syncFilterButtons();
  openDialog($("#sources-dialog"));
  loadSources();
}
async function refresh() {
  $("#refresh-button").disabled = true;
  try { const data = await api("/api/refresh", { method: "POST", body: "{}" }); showToast(data.mode === "backfill" ? "Запущен архивный сбор" : "Запущено обновление"); await loadStatus(); }
  catch (error) { showToast(error.message, true); $("#refresh-button").disabled = false; }
}
function appendMarkdownInline(container, text) {
  const tokenPattern = /(\*\*[^*]+\*\*|\[[^\]]+\]\(https?:\/\/[^\s)]+\))/g;
  let cursor = 0;
  for (const match of text.matchAll(tokenPattern)) {
    if (match.index > cursor) container.append(document.createTextNode(text.slice(cursor, match.index)));
    const token = match[0];
    if (token.startsWith("**")) {
      const strong = document.createElement("strong");
      strong.textContent = token.slice(2, -2);
      container.append(strong);
    } else {
      const linkMatch = token.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
      const link = document.createElement("a");
      link.className = "digest-link";
      link.href = linkMatch[2];
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = linkMatch[1];
      container.append(link);
    }
    cursor = match.index + token.length;
  }
  if (cursor < text.length) container.append(document.createTextNode(text.slice(cursor)));
}
function renderDigest(markdown) {
  const fragment = document.createDocumentFragment();
  let section = null;
  let list = null;
  String(markdown || "").split(/\r?\n/).forEach((rawLine) => {
    const line = rawLine.trim();
    if (!line) { list = null; return; }
    const heading = line.match(/^#{1,3}\s+(.+)$/);
    if (heading) {
      section = document.createElement("section");
      section.className = "digest-section";
      const title = document.createElement("h3");
      title.textContent = heading[1];
      section.append(title);
      fragment.append(section);
      list = null;
      return;
    }
    if (!section) {
      section = document.createElement("section");
      section.className = "digest-section";
      fragment.append(section);
    }
    const bullet = line.match(/^[-*+]\s+(.+)$/);
    if (bullet) {
      if (!list) {
        list = document.createElement("ul");
        list.className = "digest-list";
        section.append(list);
      }
      const item = document.createElement("li");
      appendMarkdownInline(item, bullet[1]);
      list.append(item);
      return;
    }
    list = null;
    const paragraph = document.createElement("p");
    appendMarkdownInline(paragraph, line);
    section.append(paragraph);
  });
  return fragment;
}
function showSummary(data) {
  state.summary = data.markdown;
  $("#markdown-output").replaceChildren(renderDigest(data.markdown));
  const generated = data.generated_at ? ` · ${formatDate(data.generated_at)}` : "";
  $("#summary-status").textContent = `${data.articles} материалов${generated}`;
  $("#copy-summary").disabled = false;
  $("#send-summary").disabled = false;
}
async function openSummary() {
  openDialog($("#summary-dialog"));
  $("#markdown-output").replaceChildren();
  $("#summary-status").textContent = "";
  $("#summary-loading").hidden = false;
  $("#copy-summary").disabled = true; $("#send-summary").disabled = true;
  state.loading = true; updateReadCount();
  try {
    try {
      showSummary(await api("/api/digest"));
    } catch (error) {
      if (!error.message.includes("ещё не сформирован")) throw error;
      showSummary(await api("/api/summarize", { method: "POST", body: JSON.stringify({ send_telegram: false }) }));
    }
  } catch (error) {
    const message = document.createElement("p");
    message.className = "digest-error";
    message.textContent = `Не удалось открыть дайджест. ${error.message}`;
    $("#markdown-output").replaceChildren(message);
    $("#summary-status").textContent = "Ошибка";
  } finally {
    state.loading = false; $("#summary-loading").hidden = true; updateReadCount();
  }
}
async function copySummary() {
  if (!state.summary) return;
  try { await navigator.clipboard.writeText(state.summary); }
  catch {
    const area = document.createElement("textarea"); area.value = state.summary; document.body.append(area); area.select(); document.execCommand("copy"); area.remove();
  }
  $("#summary-status").textContent = "Markdown скопирован";
}
async function sendSummary() {
  if (!state.summary) return;
  $("#send-summary").disabled = true;
  try { await api("/api/telegram/send", { method: "POST", body: JSON.stringify({ markdown: state.summary }) }); $("#summary-status").textContent = "Отправлено в Telegram"; }
  catch (error) { $("#summary-status").textContent = error.message; showToast(error.message, true); }
  finally { $("#send-summary").disabled = false; }
}
const SUBSCRIPTION_TAGS = [
  "proptech_и_девелопмент", "умные_здания_и_BMS", "эксплуатация_и_УК",
  "железо_и_датчики", "протоколы_и_DIY", "домофония_и_СКУД",
  "приложения_ЖКХ", "бизнес_и_рынок", "разное", "ретро_и_хобби",
];
function subscriptionPayload() {
  const form = $("#subscription-form");
  const data = new FormData(form);
  const period = ["day", "week", "month", "all"].indexOf(data.get("period") || "week");
  const scope = ["all", "russia", "international"].indexOf(data.get("scope") || "all");
  const categories = data.getAll("content_types");
  const topics = data.getAll("tags");
  const typeMask = ["industry", "ux", "hobby"].reduce((mask, key, index) => categories.includes(key) ? mask | (1 << index) : mask, 0);
  const tagMask = SUBSCRIPTION_TAGS.reduce((mask, key, index) => topics.includes(key) ? mask | (1 << index) : mask, 0);
  const automatic = form.elements.auto.checked ? 1 : 0;
  return `web1_${Math.max(0, period)}_${Math.max(0, scope)}_${typeMask.toString(16)}_${tagMask.toString(16)}_${automatic}`;
}
function updateSubscriptionLink() {
  const botUrl = state.status?.telegram?.bot_url || "https://t.me/WrdMD_bot";
  const url = new URL(botUrl);
  url.searchParams.set("start", subscriptionPayload());
  $("#subscription-link").href = url.toString();
  const topics = new FormData($("#subscription-form")).getAll("tags").length;
  const categories = new FormData($("#subscription-form")).getAll("content_types").length;
  const selection = `${topics ? `Тем: ${topics}` : "Все темы"} · ${categories ? `категорий: ${categories}` : "все категории"}`;
  $("#subscription-selection").textContent = `${selection}. В боте нажмите Start.`;
}
function openSubscription() {
  updateSubscriptionLink();
  openDialog($("#subscription-dialog"));
}
function toggleChoice(kind, value) {
  const key = kind === "type" ? "selectedTypes" : "selectedTags";
  if (!value) state[key] = [];
  else {
    const index = state[key].indexOf(value);
    if (index >= 0) state[key].splice(index, 1); else state[key].push(value);
  }
  state.page = 1;
  syncFilterButtons(); updateActiveFilter(); loadArticles();
}

$("#scope-tabs").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-scope]"); if (!button || button.dataset.scope === state.scope) return;
  state.scope = button.dataset.scope; state.page = 1;
  $$("#scope-tabs button").forEach((item) => { const active = item === button; item.classList.toggle("active", active); item.setAttribute("aria-selected", String(active)); });
  const headings = {
    all: ["02 / ВСЯ ЛЕНТА", "Все публикации — выбор за вами"],
    russia: ["02 / РОССИЯ", "Российский рынок и практика"],
    international: ["02 / ДРУГИЕ СТРАНЫ", "Мировой опыт — на русском"],
  };
  $("#feed-eyebrow").textContent = headings[state.scope][0];
  $("#feed-title").textContent = headings[state.scope][1];
  loadArticles(); loadStatus();
});
$("#period-filter").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-period]"); if (!button) return;
  state.period = button.dataset.period; state.page = 1;
  $$("#period-filter button").forEach((item) => item.classList.toggle("active", item === button));
  $("#month-input").hidden = state.period !== "month";
  if (state.period === "month" && !state.month) { const now = new Date(); state.month = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`; $("#month-input").value = state.month; }
  loadArticles();
});
$("#month-input").addEventListener("change", (event) => { state.month = event.target.value; state.page = 1; if (state.month) loadArticles(); });
$("#type-filter").addEventListener("click", (event) => { const button = event.target.closest("button[data-type]"); if (!button) return; toggleChoice("type", button.dataset.type); });
$("#tag-filter").addEventListener("click", (event) => { const button = event.target.closest("button[data-tag]"); if (!button) return; toggleChoice("tag", button.dataset.tag); });
$("#search-input").addEventListener("input", (event) => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { state.q = event.target.value.trim(); state.page = 1; updateActiveFilter(); loadArticles(); }, 350); });
$("#favorites-only").addEventListener("change", (event) => { state.favoritesOnly = event.target.checked; state.page = 1; updateActiveFilter(); loadArticles(); });
$("#reset-filters").addEventListener("click", resetFilters); $("#empty-reset").addEventListener("click", resetFilters);
$("#filter-toggle").addEventListener("click", () => { const collapsed = $(".filters").classList.toggle("collapsed"); $("#filter-toggle").textContent = collapsed ? "Показать" : "Скрыть"; $("#filter-toggle").setAttribute("aria-expanded", String(!collapsed)); });
$("#prev-page").addEventListener("click", () => { if (state.page > 1) { state.page -= 1; loadArticles(); window.scrollTo({ top: 0, behavior: "smooth" }); } });
$("#next-page").addEventListener("click", () => { if (state.page * state.pageSize < state.total) { state.page += 1; loadArticles(); window.scrollTo({ top: 0, behavior: "smooth" }); } });
$("#refresh-button").addEventListener("click", refresh); $("#summarize-button").addEventListener("click", openSummary); $("#mobile-summarize").addEventListener("click", openSummary);
$("#copy-summary").addEventListener("click", copySummary); $("#send-summary").addEventListener("click", sendSummary);
$("#close-summary").addEventListener("click", () => $("#summary-dialog").close());
$("#summary-dialog").addEventListener("click", (event) => { if (event.target === $("#summary-dialog")) $("#summary-dialog").close(); });
$("#open-sources").addEventListener("click", openSources);
$("#close-sources").addEventListener("click", () => $("#sources-dialog").close());
$("#sources-dialog").addEventListener("click", (event) => { if (event.target === $("#sources-dialog")) $("#sources-dialog").close(); });
$("#sources-search").addEventListener("input", renderSources);
$("#clear-sources").addEventListener("click", clearSelectedSources);
$("#apply-sources").addEventListener("click", () => $("#sources-dialog").close());
$("#open-subscription").addEventListener("click", openSubscription);
$("#close-subscription").addEventListener("click", () => $("#subscription-dialog").close());
$("#subscription-dialog").addEventListener("click", (event) => { if (event.target === $("#subscription-dialog")) $("#subscription-dialog").close(); });
$("#subscription-form").addEventListener("change", updateSubscriptionLink);
$("#subscription-link").addEventListener("click", updateSubscriptionLink);
$$("dialog").forEach((dialog) => dialog.addEventListener("close", syncDialogLock));

syncFilterButtons();
updateReadCount();
Promise.all([loadStatus(), loadArticles()]);
