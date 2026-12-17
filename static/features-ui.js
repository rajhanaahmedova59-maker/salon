/* =====================================================================
   Дополнительные функции сайта (подключается после app.js):
     • контакты салона, карта, WhatsApp/Instagram, скидки
     • профиль мастера: портфолио, отзывы
     • «Моя запись»: отмена, перенос, отзыв по коду и телефону
     • кабинет мастера: профиль и услуги, портфолио, выходные, отзывы
   Использует общие функции из app.js: state, apiFetch, esc, formatPrice,
   showToast, openModal, closeModal, plural, formatKzPhone, phoneIsComplete,
   getBookingDays, formatWhen, endTime, openBookingModal, loadStylists,
   loadStylistDashboard, stylistPhotoTag.
   ===================================================================== */

const WEEKDAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
let salonInfo = null;

function initFeatures() {
  setupMyBooking();
  setupLightbox();
  setupDashTabs();
  setupPortfolioUpload();
  setupDaysOff();
  loadSalonInfo();
}

/* ---------- Ссылки ---------- */

function waLink(number, text = "") {
  return `https://wa.me/${encodeURIComponent(number)}${text ? `?text=${encodeURIComponent(text)}` : ""}`;
}
function igLink(handle) {
  return `https://instagram.com/${encodeURIComponent(handle)}`;
}
function mapLink(address) {
  return `https://2gis.kz/search/${encodeURIComponent(address)}`;
}

const ICONS = {
  wa: `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm4.5 12.1c-.2-.1-1.5-.7-1.7-.8s-.4-.1-.6.1-.7.8-.8 1-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.2-.4.2-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2 5.2 5.2 0 0 0 1.1 2.7 11.8 11.8 0 0 0 4.5 4c1.7.7 2.3.8 3.2.6.5-.1 1.5-.6 1.7-1.2s.2-1.1.2-1.2-.2-.2-.5-.3z"/></svg>`,
  ig: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r="1" fill="currentColor"/></svg>`,
  map: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>`,
  phone: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/></svg>`,
};

/* ---------- Контакты салона и скидки ---------- */

async function loadSalonInfo() {
  try {
    salonInfo = await apiFetch("/api/salon");
  } catch {
    return;
  }
  renderContacts();
  renderPromo();
}

function daysLabel(days) {
  const sorted = [...days].sort((a, b) => a - b);
  if (sorted.length === 7) return "каждый день";
  const parts = [];
  let start = null;
  sorted.forEach((d, i) => {
    if (start === null) start = d;
    if (sorted[i + 1] !== d + 1) {
      parts.push(start === d ? WEEKDAY_SHORT[d] : `${WEEKDAY_SHORT[start]}–${WEEKDAY_SHORT[d]}`);
      start = null;
    }
  });
  return parts.join(", ");
}

function perkLines() {
  const lines = [];
  const { loyalty, promo } = salonInfo;
  if (promo.enabled && promo.days.length) {
    lines.push({
      title: `−${promo.percent}% в тихие часы`,
      text: `${daysLabel(promo.days)}, ${promo.from}–${promo.to}. Время со скидкой отмечено в записи.`,
    });
  }
  if (loyalty.enabled) {
    lines.push({
      title: `−${loyalty.percent}% на каждый ${loyalty.every}-й визит`,
      text: "Скидка постоянным клиентам применяется автоматически по номеру телефона.",
    });
  }
  return lines;
}

function renderPromo() {
  const el = document.getElementById("hero-promo");
  const lines = perkLines();
  el.classList.toggle("hidden", !lines.length);
  el.innerHTML = lines.map((l) => `<span class="hero-promo-item"><strong>${esc(l.title)}</strong></span>`).join("");
}

function renderContacts() {
  const s = salonInfo;
  document.getElementById("contacts-address").innerHTML = `${ICONS.map} ${esc(s.address || "Сайрам")}`;
  const buttons = [];
  if (s.phone) buttons.push(`<a class="contact-btn" href="tel:${esc(s.phone.replace(/[^\d+]/g, ""))}">${ICONS.phone} ${esc(s.phone)}</a>`);
  if (s.whatsapp)
    buttons.push(`<a class="contact-btn wa" href="${waLink(s.whatsapp, "Здравствуйте! Хочу записаться в SAYRAM STYLE")}" target="_blank" rel="noopener">${ICONS.wa} WhatsApp</a>`);
  if (s.instagram) buttons.push(`<a class="contact-btn ig" href="${igLink(s.instagram)}" target="_blank" rel="noopener">${ICONS.ig} @${esc(s.instagram)}</a>`);
  if (s.address) buttons.push(`<a class="contact-btn" href="${mapLink(s.address)}" target="_blank" rel="noopener">${ICONS.map} Открыть в 2ГИС</a>`);
  document.getElementById("contacts-buttons").innerHTML = buttons.join("");

  document.getElementById("contacts-perks").innerHTML = perkLines()
    .map((l) => `<div class="perk"><strong>${esc(l.title)}</strong><span>${esc(l.text)}</span></div>`)
    .join("");

  const map = document.getElementById("contacts-map");
  if (s.address) {
    map.innerHTML = `<iframe title="Карта" loading="lazy" referrerpolicy="no-referrer-when-downgrade"
      src="https://maps.google.com/maps?q=${encodeURIComponent(s.address)}&z=14&output=embed"></iframe>`;
  }

  const fab = document.getElementById("wa-float");
  fab.classList.toggle("hidden", !s.whatsapp);
  if (s.whatsapp) fab.href = waLink(s.whatsapp, "Здравствуйте! Хочу записаться в SAYRAM STYLE");
}

function updateHeroRating(list) {
  const rated = list.filter((s) => s.reviews_count);
  if (!rated.length) return;
  const total = rated.reduce((acc, s) => acc + s.reviews_count, 0);
  const avg = rated.reduce((acc, s) => acc + s.rating * s.reviews_count, 0) / total;
  document.getElementById("hero-rating").innerHTML =
    `<strong>${avg.toFixed(1)} ★</strong> ${total} ${plural(total, "отзыв", "отзыва", "отзывов")}`;
}

/* ---------- Звёзды ---------- */

function starsHtml(rating, size = 14) {
  const full = Math.round(rating);
  return `<span class="stars" aria-label="${rating} из 5">${[1, 2, 3, 4, 5]
    .map(
      (i) =>
        `<svg width="${size}" height="${size}" viewBox="0 0 24 24" class="${i <= full ? "on" : ""}" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`
    )
    .join("")}</span>`;
}

function reviewsHtml(reviews) {
  if (!reviews.length) {
    return `<div class="empty-state small"><strong>Отзывов пока нет.</strong><p>Отзыв можно оставить после визита в разделе «Моя запись».</p></div>`;
  }
  return reviews
    .map(
      (r) => `
      <div class="review">
        <div class="review-head">
          ${starsHtml(r.rating)}
          <strong>${esc(r.client_name)}</strong>
          <small>${esc(formatRuDate(r.date || r.created_at.slice(0, 10)))}${r.service_name ? ` · ${esc(r.service_name)}` : ""}</small>
        </div>
        ${r.text ? `<p>${esc(r.text)}</p>` : ""}
      </div>`
    )
    .join("");
}

/* ---------- Профиль мастера ---------- */

async function openProfileModal(stylist) {
  const root = document.getElementById("profile-root");
  const wa = stylist.whatsapp || salonInfo?.whatsapp || "";
  const contacts = [
    wa
      ? `<a class="contact-btn wa" href="${waLink(wa, `Здравствуйте! Хочу записаться к мастеру ${stylist.name}`)}" target="_blank" rel="noopener">${ICONS.wa} WhatsApp</a>`
      : "",
    stylist.instagram
      ? `<a class="contact-btn ig" href="${igLink(stylist.instagram)}" target="_blank" rel="noopener">${ICONS.ig} @${esc(stylist.instagram)}</a>`
      : "",
    `<a class="contact-btn" href="${mapLink(`${stylist.location}, Сайрам`)}" target="_blank" rel="noopener">${ICONS.map} На карте</a>`,
  ].join("");

  root.innerHTML = `
    <div class="pm-head">
      <div class="pm-photo" style="--accent:${esc(stylist.accent)};">${stylistPhotoTag(stylist, stylist.name)}</div>
      <div class="pm-info">
        <span class="badge badge-teal">${esc(stylist.category_label)}</span>
        <h2>${esc(stylist.name)}</h2>
        <div class="pm-sub">${esc(stylist.title)} • ${esc(stylist.experience)}</div>
        <div class="pm-rating">${
          stylist.reviews_count
            ? `${starsHtml(stylist.rating, 16)} <strong>${stylist.rating.toFixed(1)}</strong> <small>${stylist.reviews_count} ${plural(stylist.reviews_count, "отзыв", "отзыва", "отзывов")}</small>`
            : `<small>Отзывов пока нет</small>`
        }</div>
        <div class="pm-meta">${ICONS.map} ${esc(stylist.location)} · ${esc(stylist.work_hours)}</div>
        <div class="contacts-buttons">${contacts}</div>
      </div>
    </div>
    ${stylist.bio ? `<p class="pm-bio">${esc(stylist.bio)}</p>` : ""}

    <h3 class="pm-title">Услуги</h3>
    <div class="pm-services">
      ${stylist.services
        .map(
          (svc) => `
        <div class="pm-svc">
          <span>${esc(svc.name)} <small>${svc.duration_min} мин</small></span>
          <strong>${formatPrice(svc.price)}</strong>
          <button type="button" class="btn-olx-outline-sm" data-book-service="${svc.id}">Записаться</button>
        </div>`
        )
        .join("")}
    </div>

    <h3 class="pm-title">Работы мастера</h3>
    <div id="pm-gallery" class="pf-grid public"><div class="bk-loading">Загрузка…</div></div>

    <h3 class="pm-title">Отзывы клиентов</h3>
    <div id="pm-reviews"><div class="bk-loading">Загрузка…</div></div>
  `;

  root.querySelectorAll("[data-book-service]").forEach((btn) => {
    btn.addEventListener("click", () => {
      closeModal("profile-modal");
      openBookingModal(stylist, Number(btn.dataset.bookService));
    });
  });
  openModal("profile-modal");
  root.closest(".modal-panel").scrollTop = 0;

  const [portfolio, reviews] = await Promise.all([
    apiFetch(`/api/stylists/${stylist.id}/portfolio`).catch(() => ({ items: [] })),
    apiFetch(`/api/stylists/${stylist.id}/reviews`).catch(() => ({ reviews: [] })),
  ]);
  const gallery = document.getElementById("pm-gallery");
  if (!gallery) return;
  gallery.innerHTML = portfolio.items.length
    ? portfolio.items
        .map(
          (it, i) =>
            `<button type="button" class="pf-item" data-idx="${i}"><img src="${esc(it.url)}" alt="${esc(it.caption || "Работа мастера")}" loading="lazy" /></button>`
        )
        .join("")
    : `<div class="empty-state small"><strong>Мастер ещё не добавил фото работ.</strong></div>`;
  gallery.querySelectorAll(".pf-item").forEach((btn) => {
    btn.addEventListener("click", () => openLightbox(portfolio.items, Number(btn.dataset.idx)));
  });
  document.getElementById("pm-reviews").innerHTML = reviewsHtml(reviews.reviews);
}

/* ---------- Просмотр фото ---------- */

const lightbox = { items: [], idx: 0 };

function openLightbox(items, idx) {
  lightbox.items = items;
  lightbox.idx = idx;
  showLightboxItem();
  document.getElementById("lightbox").classList.remove("hidden");
}

function showLightboxItem() {
  const it = lightbox.items[lightbox.idx];
  document.getElementById("lightbox-img").src = it.url;
  document.getElementById("lightbox-caption").textContent = it.caption || "";
  const many = lightbox.items.length > 1;
  document.querySelectorAll(".lightbox-nav").forEach((b) => b.classList.toggle("hidden", !many));
}

function stepLightbox(delta) {
  const n = lightbox.items.length;
  lightbox.idx = (lightbox.idx + delta + n) % n;
  showLightboxItem();
}

function setupLightbox() {
  const box = document.getElementById("lightbox");
  const close = () => box.classList.add("hidden");
  box.querySelector(".lightbox-close").addEventListener("click", close);
  box.querySelector(".prev").addEventListener("click", () => stepLightbox(-1));
  box.querySelector(".next").addEventListener("click", () => stepLightbox(1));
  box.addEventListener("click", (e) => {
    if (e.target === box) close();
  });
  document.addEventListener("keydown", (e) => {
    if (box.classList.contains("hidden")) return;
    if (e.key === "Escape") close();
    if (e.key === "ArrowLeft") stepLightbox(-1);
    if (e.key === "ArrowRight") stepLightbox(1);
  });
}

/* ---------- «Моя запись» ---------- */

const myBooking = { code: "", phone: "", data: null, move: null };

function setupMyBooking() {
  const phone = document.getElementById("mb-phone");
  phone.addEventListener("focus", () => {
    if (!phone.value) phone.value = "+7 ";
  });
  phone.addEventListener("input", () => {
    const raw = phone.value;
    phone.value = raw.replace(/\D/g, "").length <= 1 && raw.startsWith("+7") ? "+7 " : formatKzPhone(raw);
  });
  const code = document.getElementById("mb-code");
  code.addEventListener("input", () => {
    code.value = code.value.toUpperCase().replace(/[^A-Z0-9-]/g, "");
  });

  document.getElementById("open-my-booking-btn").addEventListener("click", () => {
    try {
      const last = JSON.parse(localStorage.getItem("sayram_last_booking") || "null");
      if (last && !code.value) {
        code.value = last.code;
        phone.value = formatKzPhone(last.phone);
      }
    } catch {
      /* ничего */
    }
    document.getElementById("mb-error").classList.add("hidden");
    openModal("my-booking-modal");
  });

  document.getElementById("mb-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    myBooking.code = code.value.trim();
    myBooking.phone = phone.value.trim();
    if (!phoneIsComplete(myBooking.phone)) return mbError("Введите телефон полностью: +7 7XX XXX XX XX");
    await lookupMyBooking();
  });
}

function mbError(msg) {
  const el = document.getElementById("mb-error");
  el.textContent = msg;
  el.classList.toggle("hidden", !msg);
}

async function myBookingCall(path, extra = {}) {
  return apiFetch(path, {
    method: "POST",
    body: JSON.stringify({ code: myBooking.code, phone: myBooking.phone, ...extra }),
  });
}

async function lookupMyBooking() {
  mbError("");
  try {
    const res = await myBookingCall("/api/my-booking");
    myBooking.data = res.booking;
    myBooking.move = null;
    renderMyBooking();
  } catch (err) {
    document.getElementById("mb-result").innerHTML = "";
    mbError(err.message);
  }
}

function renderMyBooking() {
  const b = myBooking.data;
  const status = {
    confirmed: ["Принято", "badge-emerald"],
    completed: ["Выполнено", "badge-gold"],
    cancelled: ["Отменено", "badge-rose"],
  }[b.status] || ["—", ""];
  const loyalty = b.loyalty;
  let loyaltyHtml = "";
  if (loyalty && loyalty.enabled) {
    const done = loyalty.visits_done % loyalty.every;
    loyaltyHtml = `
      <div class="mb-loyalty">
        <div class="mb-dots">${Array.from({ length: loyalty.every }, (_, i) => `<span class="${i < done ? "on" : ""} ${i === loyalty.every - 1 ? "gift" : ""}"></span>`).join("")}</div>
        <small>${
          loyalty.next_is_reward
            ? `Следующий визит — со скидкой ${loyalty.percent}%!`
            : `До скидки ${loyalty.percent}%: ещё ${loyalty.visits_left} ${plural(loyalty.visits_left, "визит", "визита", "визитов")}`
        }</small>
      </div>`;
  }

  document.getElementById("mb-result").innerHTML = `
    <div class="mb-card">
      <div class="mb-card-head">
        <strong class="mb-code">${esc(b.booking_code)}</strong>
        <span class="badge ${status[1]}">${status[0]}${{ client: " вами", master: " мастером", salon: " салоном" }[b.cancelled_by] || ""}</span>
      </div>
      <div class="ticket-row"><span>Мастер:</span><strong>${esc(b.stylist_name)}</strong></div>
      <div class="ticket-row"><span>Адрес:</span><strong>${esc(b.stylist_location)}</strong></div>
      <div class="ticket-row"><span>Услуга:</span><strong>${esc(b.service_name)}</strong></div>
      <div class="ticket-row"><span>Когда:</span><strong>${esc(formatWhen(b.booking_date, b.booking_time))}–${esc(endTime(b.booking_time, b.duration_min))}</strong></div>
      <div class="ticket-row"><span>Стоимость:</span><strong>${
        b.discount_pct
          ? `<s class="bk-old-price">${formatPrice(b.base_price)}</s> ${formatPrice(b.price)} <small class="bk-promo-note">−${b.discount_pct}% · ${esc(b.discount_reason)}</small>`
          : formatPrice(b.price)
      }</strong></div>
      ${loyaltyHtml}
      <div class="mb-actions">
        ${b.can_reschedule ? `<button type="button" class="btn-olx-outline-sm" id="mb-move-btn">Перенести</button>` : ""}
        ${b.can_cancel ? `<button type="button" class="btn-olx-outline-sm danger" id="mb-cancel-btn">Отменить запись</button>` : ""}
      </div>
      ${b.status === "confirmed" && !b.can_cancel ? `<p class="ms-help">До визита меньше часа — изменить запись можно только по телефону у мастера.</p>` : ""}
      ${b.status === "cancelled" && b.cancelled_by && b.cancelled_by !== "client" ? `<p class="ms-help">Просим прощения за неудобство. Выберите другое время в разделе записи или свяжитесь с салоном.</p>` : ""}
      <div id="mb-move"></div>
      ${b.can_review ? reviewFormHtml() : ""}
      ${b.review ? `<div class="mb-review-done"><strong>Ваш отзыв</strong> ${starsHtml(b.review.rating)}${b.review.text ? `<p>${esc(b.review.text)}</p>` : ""}</div>` : ""}
    </div>`;

  document.getElementById("mb-cancel-btn")?.addEventListener("click", async () => {
    if (!confirm("Отменить запись? Время освободится для других клиентов.")) return;
    try {
      const res = await myBookingCall("/api/my-booking/cancel");
      showToast(res.message);
      await lookupMyBooking();
      loadStylists();
    } catch (err) {
      mbError(err.message);
    }
  });
  document.getElementById("mb-move-btn")?.addEventListener("click", () => {
    myBooking.move = myBooking.move ? null : { date: null, time: null };
    renderMovePanel();
  });
  if (b.can_review) wireReviewForm();
}

function renderMovePanel() {
  const box = document.getElementById("mb-move");
  if (!myBooking.move) {
    box.innerHTML = "";
    return;
  }
  const b = myBooking.data;
  const stylist = state.stylists.find((s) => s.id === b.stylist_id);
  const off = new Set(stylist?.days_off || []);
  const days = getBookingDays(14);
  myBooking.move.date ||= (days.find((d) => !off.has(d.iso)) || days[0]).iso;
  box.innerHTML = `
    <div class="mb-move">
      <strong>Новая дата и время</strong>
      <div class="bk-days">${days
        .map(
          (d) => `<button type="button" class="bk-day ${d.iso === myBooking.move.date ? "selected" : ""} ${off.has(d.iso) ? "off" : ""}"
            data-date="${d.iso}" ${off.has(d.iso) ? "disabled" : ""}><span>${esc(d.wd)}</span><strong>${d.day}</strong><span>${off.has(d.iso) ? "выходной" : esc(d.month)}</span></button>`
        )
        .join("")}</div>
      <div class="bk-times" id="mb-slots"><div class="bk-loading">Загрузка…</div></div>
      <button type="button" class="btn-olx-primary full-width" id="mb-move-save" disabled>Перенести на выбранное время</button>
    </div>`;
  box.querySelectorAll(".bk-day:not(:disabled)").forEach((btn) => {
    btn.addEventListener("click", () => {
      myBooking.move = { date: btn.dataset.date, time: null };
      renderMovePanel();
    });
  });
  document.getElementById("mb-move-save").addEventListener("click", async () => {
    try {
      const res = await myBookingCall("/api/my-booking/reschedule", { date: myBooking.move.date, time: myBooking.move.time });
      showToast(res.message);
      await lookupMyBooking();
      loadStylists();
    } catch (err) {
      mbError(err.message);
    }
  });
  loadMoveSlots();
}

async function loadMoveSlots() {
  const b = myBooking.data;
  const grid = document.getElementById("mb-slots");
  const date = myBooking.move.date;
  try {
    const data = await apiFetch(`/api/stylists/${b.stylist_id}/availability?date=${date}&service_id=${b.service_id}`);
    if (!myBooking.move || myBooking.move.date !== date) return;
    const free = data.slots.filter((s) => s.is_free);
    grid.innerHTML = free.length
      ? free
          .map(
            (s) =>
              `<button type="button" class="bk-time ${s.promo_percent ? "promo" : ""}" data-time="${s.time}">${s.time}${s.promo_percent ? `<small>−${s.promo_percent}%</small>` : ""}</button>`
          )
          .join("")
      : `<div class="bk-hint warn">На этот день свободного времени нет</div>`;
    grid.querySelectorAll(".bk-time").forEach((btn) => {
      btn.addEventListener("click", () => {
        myBooking.move.time = btn.dataset.time;
        grid.querySelectorAll(".bk-time").forEach((x) => x.classList.toggle("selected", x === btn));
        document.getElementById("mb-move-save").disabled = false;
      });
    });
  } catch (err) {
    grid.innerHTML = `<div class="alert-error">${esc(err.message)}</div>`;
  }
}

function reviewFormHtml() {
  return `
    <form class="mb-review" id="mb-review-form" novalidate>
      <strong>Как вам визит? Оцените мастера</strong>
      <div class="star-pick" role="radiogroup" aria-label="Оценка">
        ${[1, 2, 3, 4, 5]
          .map(
            (i) =>
              `<button type="button" class="star-btn" data-rating="${i}" aria-label="${i} из 5"><svg width="30" height="30" viewBox="0 0 24 24" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg></button>`
          )
          .join("")}
      </div>
      <textarea id="mb-review-text" rows="3" maxlength="500" placeholder="Пара слов о мастере (необязательно)"></textarea>
      <button type="submit" class="btn-olx-primary" disabled id="mb-review-submit">Отправить отзыв</button>
    </form>`;
}

function wireReviewForm() {
  const form = document.getElementById("mb-review-form");
  let rating = 0;
  const paint = (n) => form.querySelectorAll(".star-btn").forEach((b) => b.classList.toggle("on", Number(b.dataset.rating) <= n));
  form.querySelectorAll(".star-btn").forEach((btn) => {
    btn.addEventListener("mouseenter", () => paint(Number(btn.dataset.rating)));
    btn.addEventListener("mouseleave", () => paint(rating));
    btn.addEventListener("click", () => {
      rating = Number(btn.dataset.rating);
      paint(rating);
      document.getElementById("mb-review-submit").disabled = false;
    });
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await myBookingCall("/api/my-booking/review", {
        rating,
        text: document.getElementById("mb-review-text").value.trim(),
      });
      showToast(res.message);
      await lookupMyBooking();
      loadStylists();
    } catch (err) {
      mbError(err.message);
    }
  });
}

/* ---------- Кабинет мастера: вкладки ---------- */

let currentDashTab = "main";
let profileForm = null;

function setupDashTabs() {
  document.getElementById("dash-tabs").addEventListener("click", (e) => {
    const btn = e.target.closest(".dash-tab");
    if (btn) switchDashTab(btn.dataset.tab);
  });
}

function switchDashTab(tab) {
  currentDashTab = tab;
  document.querySelectorAll("#dash-tabs .dash-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll("#cabinet-dashboard-view .dash-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.pane !== tab));
  if (!state.stylistToken) return;
  if (tab === "profile") loadProfilePane();
  if (tab === "portfolio") loadPortfolioPane();
  if (tab === "daysoff") loadDaysOffPane();
  if (tab === "reviews") loadMyReviews();
}

// после перерисовки кабинета (смена статуса, новая запись) — ничего не сбрасываем
function onDashboardRendered() {}

async function loadProfilePane() {
  if (!profileForm) {
    profileForm = MasterForm.mount(document.getElementById("profile-form-root"), {
      mode: "edit",
      who: "stylist",
      endpoint: () => "/api/stylist/profile",
      getToken: () => state.stylistToken,
      toast: showToast,
      onCancel: () => switchDashTab("main"),
      onSaved: async (data) => {
        showToast(data.message || "Сохранено");
        await loadStylistDashboard();
        await loadStylists();
      },
    });
  }
  try {
    const { profile } = await apiFetch("/api/stylist/profile");
    profileForm.fill(profile, state.currentStylist?.photo || "");
  } catch (err) {
    showToast(err.message);
  }
}

/* ---------- Кабинет: портфолио ---------- */

function renderPortfolioGrid(items) {
  const grid = document.getElementById("pf-grid");
  grid.innerHTML = items.length
    ? items
        .map(
          (it, i) => `
        <div class="pf-item">
          <button type="button" class="pf-open" data-idx="${i}"><img src="${esc(it.url)}" alt="${esc(it.caption)}" loading="lazy" /></button>
          ${it.caption ? `<span class="pf-cap">${esc(it.caption)}</span>` : ""}
          <button type="button" class="pf-del" data-id="${it.id}" title="Удалить" aria-label="Удалить фото">✕</button>
        </div>`
        )
        .join("")
    : `<div class="empty-state small"><strong>Пока нет фото.</strong><p>Добавьте 3–6 лучших работ — клиентам проще выбрать мастера.</p></div>`;
  grid.querySelectorAll(".pf-open").forEach((b) => b.addEventListener("click", () => openLightbox(items, Number(b.dataset.idx))));
  grid.querySelectorAll(".pf-del").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm("Удалить это фото из портфолио?")) return;
      try {
        const res = await apiFetch(`/api/stylist/portfolio/${b.dataset.id}`, { method: "DELETE" });
        renderPortfolioGrid(res.items);
      } catch (err) {
        showToast(err.message);
      }
    })
  );
}

async function loadPortfolioPane() {
  try {
    const { profile } = await apiFetch("/api/stylist/profile");
    renderPortfolioGrid(profile.portfolio);
  } catch (err) {
    showToast(err.message);
  }
}

function setupPortfolioUpload() {
  document.getElementById("pf-input").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    try {
      const photo = await MasterForm.resizePhoto(file, 1400);
      const caption = document.getElementById("pf-caption").value.trim();
      const res = await apiFetch("/api/stylist/portfolio", { method: "POST", body: JSON.stringify({ photo, caption }) });
      document.getElementById("pf-caption").value = "";
      renderPortfolioGrid(res.items);
      showToast(res.message);
    } catch (err) {
      showToast(err.message);
    }
  });
}

/* ---------- Кабинет: выходные ---------- */

function renderDaysOff(days) {
  const list = document.getElementById("dayoff-list");
  list.innerHTML = days.length
    ? `<strong>Закрытые дни</strong><div class="dayoff-chips">${days
        .map((d) => `<span class="dayoff-chip">${esc(formatWhen(d))}<button type="button" data-day="${d}" aria-label="Открыть день">✕</button></span>`)
        .join("")}</div>`
    : `<div class="empty-state small"><strong>Выходных не отмечено.</strong><p>Сейчас клиенты могут записаться к вам на любой день.</p></div>`;
  list.querySelectorAll("[data-day]").forEach((b) =>
    b.addEventListener("click", async () => {
      try {
        const res = await apiFetch(`/api/stylist/days-off/${b.dataset.day}`, { method: "DELETE" });
        renderDaysOff(res.days_off);
        loadStylists();
      } catch (err) {
        showToast(err.message);
      }
    })
  );
}

async function loadDaysOffPane() {
  const today = toLocalIso(new Date());
  ["dayoff-from", "dayoff-to"].forEach((id) => (document.getElementById(id).min = today));
  document.getElementById("dayoff-conflicts").innerHTML = "";
  try {
    const { profile } = await apiFetch("/api/stylist/profile");
    renderDaysOff(profile.days_off);
  } catch (err) {
    showToast(err.message);
  }
}

function setupDaysOff() {
  const from = document.getElementById("dayoff-from");
  const to = document.getElementById("dayoff-to");
  from.addEventListener("change", () => {
    if (!to.value || to.value < from.value) to.value = from.value;
  });
  document.getElementById("dayoff-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!from.value) return showToast("Выберите дату");
    try {
      const res = await apiFetch("/api/stylist/days-off", {
        method: "POST",
        body: JSON.stringify({ from: from.value, to: to.value || from.value }),
      });
      renderDaysOff(res.days_off);
      document.getElementById("dayoff-conflicts").innerHTML = res.conflicts.length
        ? `<div class="alert-warn"><strong>На эти дни уже есть записи — предупредите клиентов:</strong>${res.conflicts
            .map((c) => `<div>${esc(formatWhen(c.booking_date, c.booking_time))} · ${esc(c.client_name)} · ${esc(c.client_phone)} · ${esc(c.service_name)}</div>`)
            .join("")}</div>`
        : "";
      showToast("Выходные сохранены");
      loadStylists();
    } catch (err) {
      showToast(err.message);
    }
  });
}

/* ---------- Кабинет: отзывы ---------- */

async function loadMyReviews() {
  const box = document.getElementById("my-reviews");
  try {
    const data = await apiFetch("/api/stylist/reviews");
    box.innerHTML = `
      <div class="my-rating">
        ${data.count ? `${starsHtml(data.rating, 20)} <strong>${data.rating.toFixed(1)}</strong>` : ""}
        <span>${data.count} ${plural(data.count, "отзыв", "отзыва", "отзывов")}</span>
      </div>
      <p class="ms-help">Отзыв может оставить только клиент, чей визит вы отметили «Выполнено».</p>
      ${reviewsHtml(data.reviews)}`;
  } catch (err) {
    box.innerHTML = `<div class="alert-error">${esc(err.message)}</div>`;
  }
}
