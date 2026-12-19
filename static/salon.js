// Кабинет салона: отчёт для владельца (отдельная страница /salon)
const RU_MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatPrice(amount) {
  return `${Number(amount || 0).toLocaleString("ru-RU")} ₸`;
}

function showToast(message) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => {
    el.classList.add("hidden");
  }, 3600);
}

function toLocalIso(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function getPeriodRange(period) {
  const now = new Date();
  const today = toLocalIso(now);
  if (period === "today") return { from: today, to: today };
  if (period === "week") {
    const start = new Date(now);
    const shift = (now.getDay() + 6) % 7; // понедельник — начало недели
    start.setDate(now.getDate() - shift);
    const end = new Date(start);
    end.setDate(start.getDate() + 6);
    return { from: toLocalIso(start), to: toLocalIso(end) };
  }
  if (period === "month") {
    const start = new Date(now.getFullYear(), now.getMonth(), 1);
    const end = new Date(now.getFullYear(), now.getMonth() + 1, 0);
    return { from: toLocalIso(start), to: toLocalIso(end) };
  }
  return { from: "", to: "9999-12-31" };
}



const owner = {
  token: localStorage.getItem("sayram_owner_token") || "",
  period: "month",
  from: "",
  to: "",
  tab: "report",
};

async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body) headers["Content-Type"] = "application/json";
  if (owner.token) headers["Authorization"] = `Bearer ${owner.token}`;
  const resp = await fetch(url, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.error || "Произошла ошибка");
    err.status = resp.status;
    throw err;
  }
  return data;
}

const ownerFetch = apiFetch;

function formatRuDate(iso) {
  if (!iso) return "";
  const [y, m, d] = iso.split("-");
  return `${Number(d)} ${RU_MONTHS[Number(m) - 1]} ${y}`;
}

function showOwnerLogin() {
  document.getElementById("owner-login-view").classList.remove("hidden");
  document.getElementById("owner-report-view").classList.add("hidden");
  document.getElementById("owner-pin").value = "";
  setTimeout(() => document.getElementById("owner-pin").focus(), 50);
}


async function loadOwnerReport() {
  if (owner.token) loadOwnerFaqs(); // счётчик новых вопросов на вкладке
  let from = owner.from;
  let to = owner.to;
  if (owner.period !== "custom") {
    const range = getPeriodRange(owner.period);
    from = range.from;
    to = owner.period === "all" ? "" : range.to;
  }
  const params = new URLSearchParams();
  if (from) params.set("from", from);
  if (to) params.set("to", to);

  try {
    const [data, analytics] = await Promise.all([
      ownerFetch(`/api/owner/report?${params.toString()}`),
      ownerFetch(`/api/owner/analytics?${params.toString()}`),
    ]);
    document.getElementById("owner-login-view").classList.add("hidden");
    document.getElementById("owner-report-view").classList.remove("hidden");
    renderOwnerReport(data);
    renderAnalytics(analytics);
  } catch (err) {
    if (err.status === 401) {
      owner.token = "";
      localStorage.removeItem("sayram_owner_token");
      showOwnerLogin();
    } else {
      showToast(err.message);
    }
  }
}

function renderOwnerBars(items, labelKey, valueKey, extra) {
  if (!items.length) {
    return `<div class="owner-empty">Нет данных за этот период</div>`;
  }
  const max = Math.max(...items.map((i) => i[valueKey]), 1);
  return items
    .map(
      (i) => `
      <div class="owner-bar-row">
        <div class="owner-bar-label">
          <span>${esc(i[labelKey])}</span>
          <strong>${formatPrice(i[valueKey])}${extra ? ` <small>${extra(i)}</small>` : ""}</strong>
        </div>
        <div class="owner-bar-track"><div class="owner-bar-fill" style="width:${Math.max(3, (i[valueKey] / max) * 100)}%"></div></div>
      </div>`
    )
    .join("");
}

function renderOwnerReport(data) {
  document.querySelectorAll("#owner-periods .finance-period").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.period === owner.period);
  });

  const label =
    data.from && data.to
      ? data.from === data.to
        ? formatRuDate(data.from)
        : `${formatRuDate(data.from)} — ${formatRuDate(data.to)}`
      : data.from
      ? `с ${formatRuDate(data.from)}`
      : "За всё время";
  document.getElementById("owner-range-label").textContent = label;

  const t = data.totals;
  const profitCls = t.profit >= 0 ? "pos" : "neg";
  document.getElementById("owner-kpis").innerHTML = `
    <div class="owner-kpi">
      <span>Пришло клиентов</span>
      <strong>${t.visits}</strong>
      <small>${t.unique_clients} разных клиентов</small>
    </div>
    <div class="owner-kpi">
      <span>Доход</span>
      <strong class="pos">${formatPrice(t.revenue)}</strong>
      <small>средний чек ${formatPrice(t.avg_check)}</small>
    </div>
    <div class="owner-kpi">
      <span>Расходы</span>
      <strong class="neg">${formatPrice(t.expenses)}</strong>
      <small>материалы, аренда и др.</small>
    </div>
    <div class="owner-kpi owner-kpi-accent">
      <span>Чистая прибыль</span>
      <strong class="${profitCls}">${formatPrice(t.profit)}</strong>
      <small>доход − расходы</small>
    </div>
    <div class="owner-kpi">
      <span>Записаны вперёд</span>
      <strong>${t.upcoming}</strong>
      <small>ожидается ${formatPrice(t.expected)}</small>
    </div>
    <div class="owner-kpi">
      <span>Отмены</span>
      <strong>${t.cancelled}</strong>
      <small>отменённые записи</small>
    </div>
  `;

  const body = document.getElementById("owner-stylists");
  body.innerHTML = data.stylists
    .map(
      (r) => `
      <tr>
        <td><strong>${esc(r.name)}</strong><br /><small class="owner-muted">${esc(r.title)}</small></td>
        <td>${r.visits}</td>
        <td>${r.unique_clients}</td>
        <td>${r.upcoming}</td>
        <td>${r.cancelled}</td>
        <td class="pos">${formatPrice(r.revenue)}</td>
        <td class="neg">${formatPrice(r.expenses)}</td>
        <td class="${r.profit >= 0 ? "pos" : "neg"}"><strong>${formatPrice(r.profit)}</strong></td>
        <td>${formatPrice(r.avg_check)}</td>
      </tr>`
    )
    .join("") +
    `
      <tr class="owner-total-row">
        <td><strong>Итого</strong></td>
        <td>${t.visits}</td>
        <td>${t.unique_clients}</td>
        <td>${t.upcoming}</td>
        <td>${t.cancelled}</td>
        <td class="pos">${formatPrice(t.revenue)}</td>
        <td class="neg">${formatPrice(t.expenses)}</td>
        <td class="${profitCls}"><strong>${formatPrice(t.profit)}</strong></td>
        <td>${formatPrice(t.avg_check)}</td>
      </tr>`;

  document.getElementById("owner-services").innerHTML = renderOwnerBars(
    data.top_services,
    "name",
    "revenue",
    (i) => `· ${i.count} раз`
  );
  document.getElementById("owner-expense-cats").innerHTML = renderOwnerBars(
    data.expense_categories,
    "category",
    "amount"
  );

  const daysEl = document.getElementById("owner-days");
  if (!data.days.length) {
    daysEl.innerHTML = `<div class="owner-empty">Нет выполненных записей за этот период</div>`;
  } else {
    const days = data.days.slice(-31);
    const max = Math.max(...days.map((d) => d.revenue), 1);
    daysEl.innerHTML = days
      .map((d) => {
        const [, m, dd] = d.date.split("-");
        return `
          <div class="owner-day" title="${formatRuDate(d.date)}: ${d.visits} клиентов, ${formatPrice(d.revenue)}">
            <div class="owner-day-bar" style="height:${Math.max(4, (d.revenue / max) * 100)}%"></div>
            <span>${Number(dd)}.${m}</span>
          </div>`;
      })
      .join("");
  }
}

/* ---------- Аналитика ---------- */

function plural(n, one, few, many) {
  const n10 = n % 10;
  const n100 = n % 100;
  if (n10 === 1 && n100 !== 11) return one;
  if (n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14)) return few;
  return many;
}

function recordsLabel(n) {
  return `${n} ${plural(n, "запись", "записи", "записей")}`;
}

function changeBadge(cur, prev, { invert = false, suffix = "%" } = {}) {
  if (!prev && !cur) return `<span class="an-delta flat">—</span>`;
  if (!prev) {
    const good = invert ? cur < 0 : cur > 0;
    return `<span class="an-delta ${good ? "up" : "down"}">${cur > 0 ? "▲" : "▼"} было 0</span>`;
  }
  const diff = Math.round(((cur - prev) / prev) * 100);
  if (diff === 0) return `<span class="an-delta flat">0${suffix}</span>`;
  const good = invert ? diff < 0 : diff > 0;
  return `<span class="an-delta ${good ? "up" : "down"}">${diff > 0 ? "▲" : "▼"} ${Math.abs(diff)}${suffix}</span>`;
}

function renderColumns(items, labelKey, valueKey, titleFn) {
  const max = Math.max(...items.map((i) => i[valueKey]), 1);
  const empty = items.every((i) => !i[valueKey]);
  if (empty) return `<div class="owner-empty">Нет записей за этот период</div>`;
  return items
    .map(
      (i) => `
      <div class="owner-day" title="${esc(titleFn(i))}">
        <em>${i[valueKey] || ""}</em>
        <div class="owner-day-bar" style="height:${i[valueKey] ? Math.max(6, (i[valueKey] / max) * 100) : 2}%"></div>
        <span>${esc(i[labelKey])}</span>
      </div>`
    )
    .join("");
}

function renderAnalytics(a) {
  const c = a.current;
  const p = a.previous;
  document.getElementById("an-prev-label").textContent =
    `${formatRuDate(a.from)} — ${formatRuDate(a.to)}  против  ${formatRuDate(p.from)} — ${formatRuDate(p.to)}`;

  const cards = [
    { label: "Доход", cur: formatPrice(c.revenue), prev: formatPrice(p.revenue), badge: changeBadge(c.revenue, p.revenue) },
    { label: "Пришло клиентов", cur: c.visits, prev: p.visits, badge: changeBadge(c.visits, p.visits) },
    { label: "Прибыль", cur: formatPrice(c.profit), prev: formatPrice(p.profit), badge: changeBadge(c.profit, p.profit) },
    { label: "Средний чек", cur: formatPrice(c.avg_check), prev: formatPrice(p.avg_check), badge: changeBadge(c.avg_check, p.avg_check) },
    { label: "Все записи", cur: c.bookings, prev: p.bookings, badge: changeBadge(c.bookings, p.bookings) },
    {
      label: "Доля отмен",
      cur: `${c.cancel_rate}%`,
      prev: `${p.cancel_rate}%`,
      badge: changeBadge(c.cancel_rate, p.cancel_rate, { invert: true }),
    },
  ];
  document.getElementById("an-compare").innerHTML = cards
    .map(
      (k) => `
      <div class="owner-kpi">
        <span>${k.label}</span>
        <strong>${k.cur} ${k.badge}</strong>
        <small>было: ${k.prev}</small>
      </div>`
    )
    .join("");

  document.getElementById("an-insights").innerHTML = a.insights.length
    ? `<h3 class="owner-subtitle">Подсказки</h3><ul>${a.insights.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`
    : "";

  document.getElementById("an-occupancy-note").innerHTML =
    `Занято рабочего времени по салону (с учётом длительности услуг): <strong>${a.salon_occupancy}%</strong> · ${a.occupancy[0]?.slots || 0} рабочих часов на мастера за период`;
  const maxBooked = Math.max(...a.occupancy.map((o) => o.booked), 1);
  document.getElementById("an-occupancy").innerHTML = a.occupancy
    .map(
      (o) => `
      <div class="owner-bar-row">
        <div class="owner-bar-label">
          <span>${esc(o.name)}</span>
          <strong>${o.booked} зап. <small>· ${o.percent}%</small></strong>
        </div>
        <div class="owner-bar-track"><div class="owner-bar-fill" style="width:${o.booked ? Math.max(3, (o.booked / maxBooked) * 100) : 0}%"></div></div>
      </div>`
    )
    .join("");

  const cl = a.clients;
  const newPct = cl.total ? Math.round((cl.new / cl.total) * 100) : 0;
  document.getElementById("an-clients").innerHTML = `
    <div class="an-client-split">
      <div><strong>${cl.total}</strong><span>всего</span></div>
      <div><strong>${cl.new}</strong><span>новые</span></div>
      <div><strong>${cl.returning}</strong><span>постоянные</span></div>
    </div>
    <div class="an-split-bar" title="Новые ${newPct}% / постоянные ${100 - newPct}%">
      <div style="width:${cl.total ? newPct : 0}%"></div>
    </div>`;

  document.getElementById("an-top-clients").innerHTML = a.top_clients.length
    ? `<div class="an-top-list">${a.top_clients
        .map(
          (t, i) => `
          <div class="an-top-row">
            <span class="an-rank">${i + 1}</span>
            <div><strong>${esc(t.name)}</strong><small>${esc(t.phone)} · ${t.visits} ${plural(t.visits, "визит", "визита", "визитов")}</small></div>
            <strong>${formatPrice(t.spent)}</strong>
          </div>`
        )
        .join("")}</div>`
    : `<div class="owner-empty">Пока нет выполненных визитов</div>`;

  document.getElementById("an-weekdays").innerHTML = renderColumns(
    a.weekdays,
    "day",
    "bookings",
    (w) => `${w.day}: ${recordsLabel(w.bookings)}, доход ${formatPrice(w.revenue)}`
  );
  document.getElementById("an-hours").innerHTML = renderColumns(
    a.hours,
    "time",
    "bookings",
    (h) => `${h.time}: ${recordsLabel(h.bookings)}`
  );

  document.getElementById("an-categories").innerHTML = a.categories.length
    ? renderOwnerBars(
        a.categories.map((x) => ({ ...x, value: x.revenue || 0 })),
        "category",
        "value",
        (x) => `· ${recordsLabel(x.bookings)}`
      )
    : `<div class="owner-empty">Нет записей за этот период</div>`;
}

/* ---------- Мастера: список и добавление (форма — в master-form.js) ---------- */

function masterAvatar(s) {
  return s.photo
    ? `<img src="${esc(s.photo)}" alt="" />`
    : `<span>${esc(s.initials || "")}</span>`;
}

async function loadMasters() {
  const listEl = document.getElementById("ms-list");
  try {
    const data = await ownerFetch("/api/owner/stylists");
    document.getElementById("ms-count").textContent = `· ${data.stylists.length}`;
    const active = data.stylists.filter((s) => s.is_active).length;
    document.getElementById("ms-count").textContent = `· ${active}${active !== data.stylists.length ? ` (+${data.stylists.length - active} в архиве)` : ""}`;
    // сначала работающие мастера, архив — внизу
    const sorted = [...data.stylists].sort((a, b) => Number(b.is_active) - Number(a.is_active));
    listEl.innerHTML = sorted
      .map(
        (s) => `
        <div class="ms-row ${s.is_active ? "" : "ms-archived"}">
          <div class="ms-avatar">${masterAvatar(s)}</div>
          <div class="ms-info">
            <strong>${esc(s.name)}${s.is_active ? "" : " · в архиве"}</strong>
            <small>${esc(s.title)} · ${esc(s.category_label)}${s.reviews_count ? ` · ★ ${s.rating.toFixed(1)} (${s.reviews_count})` : ""}</small>
            <small class="owner-muted">Логин: <code>${esc(s.username)}</code> · ${esc(s.work_hours)} · ${s.services.length} ${plural(s.services.length, "услуга", "услуги", "услуг")}</small>
            <div class="ms-row-actions">
              ${
                s.is_active
                  ? `<button type="button" class="btn-olx-outline-sm" data-ms-edit="${s.id}">Изменить</button>
                     <button type="button" class="btn-olx-outline-sm" data-ms-pin="${s.id}" data-name="${esc(s.name)}">Новый PIN</button>
                     <button type="button" class="btn-olx-outline-sm danger" data-ms-archive="${s.id}" data-name="${esc(s.name)}">Убрать с сайта</button>`
                  : `<button type="button" class="btn-olx-outline-sm" data-ms-restore="${s.id}">Вернуть на сайт</button>`
              }
            </div>
          </div>
          <div class="ms-meta">
            ${s.is_active ? `<span class="badge ${s.is_available ? "badge-emerald" : "badge-rose"}">${s.is_available ? "Свободен" : "Занят"}</span>` : ""}
            <small>впереди: ${recordsLabel(s.upcoming)}</small>
          </div>
        </div>`
      )
      .join("");
    wireMasterActions(listEl, data.stylists);
  } catch (err) {
    if (err.status === 401) {
      owner.token = "";
      localStorage.removeItem("sayram_owner_token");
      showOwnerLogin();
    } else {
      listEl.innerHTML = `<div class="alert-error">${esc(err.message)}</div>`;
    }
  }
}

let masterForm = null;
let editForm = null;
let editingId = null;

function closeEditForm() {
  editingId = null;
  document.getElementById("ms-edit-root").classList.add("hidden");
}

async function openEditForm(id, stylists) {
  toggleMasterForm(false);
  try {
    const { profile } = await ownerFetch(`/api/owner/stylists/${id}`);
    editingId = id;
    const s = stylists.find((x) => x.id === id);
    editForm.fill(profile, s?.photo || "");
    const root = document.getElementById("ms-edit-root");
    root.classList.remove("hidden");
    root.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    showToast(err.message);
  }
}

function wireMasterActions(listEl, stylists) {
  listEl.querySelectorAll("[data-ms-edit]").forEach((b) =>
    b.addEventListener("click", () => openEditForm(Number(b.dataset.msEdit), stylists))
  );
  listEl.querySelectorAll("[data-ms-pin]").forEach((b) =>
    b.addEventListener("click", async () => {
      const pin = prompt(
        `Новый PIN для «${b.dataset.name}».\nВведите 4 цифры или оставьте пустым — PIN придумается сам.\nСтарый PIN перестанет работать, мастер выйдет из кабинета на всех устройствах.`,
        ""
      );
      if (pin === null) return;
      try {
        const res = await ownerFetch(`/api/owner/stylists/${b.dataset.msPin}/pin`, {
          method: "POST",
          body: JSON.stringify({ pin: pin.trim() }),
        });
        alert(`Готово!\n\nЛогин: ${res.username}\nНовый PIN: ${res.pin}\n\nПередайте его мастеру.`);
      } catch (err) {
        showToast(err.message);
      }
    })
  );
  listEl.querySelectorAll("[data-ms-archive]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm(`Убрать мастера «${b.dataset.name}» с сайта?\nИстория записей и отчёты сохранятся, мастера можно будет вернуть.`)) return;
      const url = `/api/owner/stylists/${b.dataset.msArchive}`;
      try {
        let res;
        try {
          res = await ownerFetch(url, { method: "DELETE" });
        } catch (err) {
          if (err.status !== 409) throw err;
          if (!confirm(err.message + "\nКлиентов нужно будет предупредить самим.")) return;
          res = await ownerFetch(`${url}?force=1`, { method: "DELETE" });
        }
        showToast(res.message);
        if (editingId === Number(b.dataset.msArchive)) closeEditForm();
        await loadMasters();
      } catch (err) {
        showToast(err.message);
      }
    })
  );
  listEl.querySelectorAll("[data-ms-restore]").forEach((b) =>
    b.addEventListener("click", async () => {
      try {
        const res = await ownerFetch(`/api/owner/stylists/${b.dataset.msRestore}/restore`, { method: "POST" });
        showToast(res.message);
        await loadMasters();
      } catch (err) {
        showToast(err.message);
      }
    })
  );
}

function toggleMasterForm(open) {
  if (open) closeEditForm();
  document.getElementById("ms-form-root").classList.toggle("hidden", !open);
  document.getElementById("ms-open-form").classList.toggle("hidden", open);
  if (open) {
    masterForm.reset();
    masterForm.focus();
  }
}

function setupMastersTab() {
  masterForm = MasterForm.mount(document.getElementById("ms-form-root"), {
    getToken: () => owner.token,
    toast: showToast,
    onCancel: () => toggleMasterForm(false),
    onCreated: async (stylist, creds) => {
      showToast(`${creds.message}. Вход: ${creds.username} / PIN ${creds.pin}`);
      toggleMasterForm(false);
      await loadMasters();
    },
  });
  editForm = MasterForm.mount(document.getElementById("ms-edit-root"), {
    mode: "edit",
    who: "owner",
    endpoint: () => `/api/owner/stylists/${editingId}`,
    getToken: () => owner.token,
    toast: showToast,
    onCancel: closeEditForm,
    onSaved: async (data) => {
      showToast(data.message || "Сохранено");
      closeEditForm();
      await loadMasters();
    },
  });
  document.getElementById("ms-open-form").addEventListener("click", () => toggleMasterForm(true));
}

/* ---------- Контакты и скидки ---------- */

const WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

async function loadSettings() {
  try {
    const { settings: s, telegram_enabled } = await ownerFetch("/api/owner/settings");
    const set = (id, v) => (document.getElementById(id).value = v ?? "");
    set("st-phone", s.phone);
    set("st-whatsapp", s.whatsapp ? `+${s.whatsapp}` : "");
    set("st-instagram", s.instagram ? `@${s.instagram}` : "");
    set("st-address", s.address);
    document.getElementById("st-promo-on").checked = s.promo_enabled;
    set("st-promo-pct", s.promo_percent);
    set("st-promo-from", s.promo_from);
    set("st-promo-to", s.promo_to);
    document.getElementById("st-promo-days").innerHTML = WEEKDAYS_RU.map(
      (d, i) => `<label><input type="checkbox" value="${i}" ${s.promo_days.includes(i) ? "checked" : ""} /> ${d}</label>`
    ).join("");
    document.getElementById("st-loyal-on").checked = s.loyalty_enabled;
    set("st-loyal-every", s.loyalty_every);
    set("st-loyal-pct", s.loyalty_percent);
    document.getElementById("st-telegram-status").innerHTML = telegram_enabled
      ? "Бот подключён: новые записи, отмены и переносы приходят в Telegram салона и мастерам, указавшим свой chat id."
      : "Выключено. Чтобы включить, создайте бота у @BotFather и запустите сервер с переменными <code>TELEGRAM_BOT_TOKEN</code> и <code>TELEGRAM_SALON_CHAT</code> (chat id салона).";
  } catch (err) {
    showToast(err.message);
  }
}

function setupSettings() {
  document.getElementById("forget-btn").addEventListener("click", async () => {
    const phone = document.getElementById("forget-phone").value.trim();
    if (!phone) return showToast("Укажите телефон клиента");
    if (!confirm(`Удалить имя и телефон клиента ${phone} из всех записей? Отменить это нельзя.`)) return;
    try {
      const res = await ownerFetch("/api/owner/clients/forget", { method: "POST", body: JSON.stringify({ phone }) });
      document.getElementById("forget-phone").value = "";
      showToast(res.message);
    } catch (err) {
      showToast(err.message);
    }
  });
  document.getElementById("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("settings-error");
    errEl.classList.add("hidden");
    const val = (id) => document.getElementById(id).value.trim();
    const payload = {
      phone: val("st-phone"),
      whatsapp: val("st-whatsapp"),
      instagram: val("st-instagram"),
      address: val("st-address"),
      promo_enabled: document.getElementById("st-promo-on").checked,
      promo_percent: Number(val("st-promo-pct")),
      promo_from: val("st-promo-from"),
      promo_to: val("st-promo-to"),
      promo_days: [...document.querySelectorAll("#st-promo-days input:checked")].map((i) => Number(i.value)),
      loyalty_enabled: document.getElementById("st-loyal-on").checked,
      loyalty_every: Number(val("st-loyal-every")),
      loyalty_percent: Number(val("st-loyal-pct")),
    };
    try {
      const res = await ownerFetch("/api/owner/settings", { method: "PUT", body: JSON.stringify(payload) });
      showToast(res.message);
      await loadSettings();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });
}

/* ---------- Вопросы с сайта (модерация) ---------- */

async function loadOwnerFaqs() {
  const list = document.getElementById("faq-mod-list");
  try {
    const { faqs } = await ownerFetch("/api/owner/faqs");
    const pending = faqs.filter((f) => !f.is_answered).length;
    document.getElementById("faq-pending-count").textContent = pending ? `(${pending})` : "";
    if (!list) return;
    if (!faqs.length) {
      list.innerHTML = `<div class="empty-state"><strong>Вопросов пока нет.</strong></div>`;
      return;
    }
    list.innerHTML = faqs
      .map(
        (f) => `
        <div class="faq-mod-item ${f.is_answered ? "" : "pending"}" data-id="${f.id}">
          <div class="faq-mod-meta">${esc(f.topic)} · ${esc(f.asked_by || "Гость")} · ${esc((f.created_at || "").replace("T", " ").slice(0, 16))}
            · <strong>${f.is_answered ? "Опубликован" : "Ждёт ответа"}</strong></div>
          <div class="faq-mod-q">${esc(f.question)}</div>
          <textarea maxlength="2000" placeholder="Ответ салона">${esc(f.answer || "")}</textarea>
          <div class="faq-mod-actions">
            <button type="button" class="btn-olx-primary" data-act="publish">${f.is_answered ? "Сохранить ответ" : "Ответить и опубликовать"}</button>
            ${f.is_answered ? `<button type="button" class="btn-olx-outline-sm" data-act="hide">Скрыть с сайта</button>` : ""}
            <button type="button" class="btn-olx-outline-sm" data-act="delete">Удалить</button>
          </div>
        </div>`
      )
      .join("");
  } catch (err) {
    showToast(err.message);
  }
}

function setupOwnerFaqs() {
  document.getElementById("faq-mod-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const item = btn.closest(".faq-mod-item");
    const id = item.dataset.id;
    const answer = item.querySelector("textarea").value.trim();
    try {
      if (btn.dataset.act === "delete") {
        if (!confirm("Удалить этот вопрос?")) return;
        await ownerFetch(`/api/owner/faqs/${id}`, { method: "DELETE" });
        showToast("Вопрос удалён");
      } else {
        const publish = btn.dataset.act === "publish";
        const res = await ownerFetch(`/api/owner/faqs/${id}`, { method: "PATCH", body: JSON.stringify({ answer, publish }) });
        showToast(res.message);
      }
      await loadOwnerFaqs();
    } catch (err) {
      showToast(err.message);
    }
  });
}

/* ---------- Excel ---------- */

function currentRangeParams() {
  let from = owner.from;
  let to = owner.to;
  if (owner.period !== "custom") {
    const range = getPeriodRange(owner.period);
    from = range.from;
    to = owner.period === "all" ? "" : range.to;
  }
  const params = new URLSearchParams();
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  return params;
}

async function downloadExcel() {
  const btn = document.getElementById("owner-export-btn");
  btn.disabled = true;
  try {
    const resp = await fetch(`/api/owner/export.xlsx?${currentRangeParams().toString()}`, {
      headers: { Authorization: `Bearer ${owner.token}` },
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      throw new Error(data.error || "Не удалось скачать отчёт");
    }
    const blob = await resp.blob();
    const name = /filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") || "")?.[1] || "sayram-report.xlsx";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
  }
}
function setupOwnerReport() {
  document.querySelectorAll(".owner-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      owner.tab = btn.dataset.tab;
      document.querySelectorAll(".owner-tab").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("tab-report").classList.toggle("hidden", owner.tab !== "report");
      document.getElementById("tab-analytics").classList.toggle("hidden", owner.tab !== "analytics");
      document.getElementById("tab-masters").classList.toggle("hidden", owner.tab !== "masters");
      document.getElementById("tab-settings").classList.toggle("hidden", owner.tab !== "settings");
      document.getElementById("tab-faqs").classList.toggle("hidden", owner.tab !== "faqs");
      // период не нужен для списка мастеров, настроек и вопросов
      document.querySelector(".owner-filters").classList.toggle("hidden", ["masters", "settings", "faqs"].includes(owner.tab));
      if (owner.tab === "masters") loadMasters();
      if (owner.tab === "settings") loadSettings();
      if (owner.tab === "faqs") loadOwnerFaqs();
    });
  });
  setupMastersTab();
  setupSettings();
  setupOwnerFaqs();
  document.getElementById("owner-export-btn").addEventListener("click", downloadExcel);

  document.getElementById("owner-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("owner-login-error");
    errEl.classList.add("hidden");
    try {
      const res = await apiFetch("/api/owner/login", {
        method: "POST",
        body: JSON.stringify({ pin: document.getElementById("owner-pin").value.trim() }),
      });
      owner.token = res.token;
      localStorage.setItem("sayram_owner_token", res.token);
      await loadOwnerReport();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  document.getElementById("owner-logout-btn").addEventListener("click", async () => {
    try {
      await ownerFetch("/api/owner/logout", { method: "POST" });
    } catch {
      /* ignore */
    }
    owner.token = "";
    localStorage.removeItem("sayram_owner_token");
    showOwnerLogin();
  });

  document.getElementById("owner-periods").addEventListener("click", async (e) => {
    const btn = e.target.closest(".finance-period");
    if (!btn) return;
    owner.period = btn.dataset.period;
    document.getElementById("owner-from").value = "";
    document.getElementById("owner-to").value = "";
    await loadOwnerReport();
  });

  document.getElementById("owner-apply-range").addEventListener("click", async () => {
    const from = document.getElementById("owner-from").value;
    const to = document.getElementById("owner-to").value;
    if (!from && !to) {
      showToast("Выберите даты");
      return;
    }
    if (from && to && from > to) {
      showToast("Дата «с» позже даты «по»");
      return;
    }
    owner.period = "custom";
    owner.from = from;
    owner.to = to;
    await loadOwnerReport();
  });
}


setupOwnerReport();
if (owner.token) {
  loadOwnerReport();
} else {
  showOwnerLogin();
}
