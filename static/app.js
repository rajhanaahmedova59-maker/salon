const RU_WEEKDAYS = ["Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"];
const RU_MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

const savedFavs = (() => {
  try {
    return new Set(JSON.parse(localStorage.getItem("sayram_fav_stylists") || "[]"));
  } catch {
    return new Set();
  }
})();

const state = {
  stylists: [],
  category: "all",
  query: "",
  availableOnly: false,
  favoritesOnly: false,
  sortBy: "default",
  viewMode: "list",
  favorites: savedFavs,
  faqs: [],
  booking: {
    stylist: null,
    serviceId: null,
    date: null,
    time: null,
  },
  stylistToken: localStorage.getItem("sayram_stylist_token") || "",
  currentStylist: null,
  finance: {
    period: "month",
    bookings: [],
    expenses: [],
  },
};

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

function persistFavorites() {
  localStorage.setItem("sayram_fav_stylists", JSON.stringify([...state.favorites]));
  document.getElementById("fav-count").textContent = String(state.favorites.size);
}

async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  if (state.stylistToken && !headers["Authorization"]) {
    headers["Authorization"] = `Bearer ${state.stylistToken}`;
  }
  const resp = await fetch(url, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.error || "Произошла ошибка");
    err.status = resp.status;
    throw err;
  }
  return data;
}

/* ---------- OLX Listings Feed ---------- */

async function loadStylists() {
  const params = new URLSearchParams();
  if (state.category !== "all") params.set("category", state.category);
  if (state.query.trim()) params.set("q", state.query.trim());
  if (state.availableOnly) params.set("available_only", "1");

  const data = await apiFetch(`/api/stylists?${params.toString()}`);
  state.stylists = data.stylists || [];
  renderStylists();

  if (state.category === "all" && !state.query.trim() && !state.availableOnly) {
    updateHeroStats(state.stylists);
  }
}

function updateHeroStats(allStylists) {
  const total = allStylists.length;
  const freeCount = allStylists.filter((s) => s.is_available).length;
  const freeSlots = allStylists.reduce((acc, s) => acc + (s.free_today_count || 0), 0);

  document.getElementById("stat-total-stylists").textContent = String(total);
  document.getElementById("stat-free-stylists").textContent = String(freeCount);
  document.getElementById("stat-free-slots").textContent = String(freeSlots);
  if (typeof updateHeroRating === "function") updateHeroRating(allStylists);

  // фото в главном баннере — из каталога (по id), а не по имени файла с логином мастера
  const preferred = [3, 1, 2];
  const withPhoto = allStylists.filter((s) => s.photo);
  withPhoto.sort((a, b) => {
    const ia = preferred.indexOf(a.id), ib = preferred.indexOf(b.id);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  document.querySelectorAll("img[data-hero-photo]").forEach((img) => {
    const s = withPhoto[Number(img.dataset.heroPhoto)];
    if (s && img.getAttribute("src") !== s.photo) img.src = s.photo;
  });
}

function getProcessedStylists() {
  let items = [...state.stylists];
  if (state.favoritesOnly) {
    items = items.filter((s) => state.favorites.has(s.id));
  }
  if (state.sortBy === "price_asc") {
    items.sort((a, b) => a.min_price - b.min_price);
  } else if (state.sortBy === "price_desc") {
    items.sort((a, b) => b.min_price - a.min_price);
  } else if (state.sortBy === "rating") {
    items.sort((a, b) => b.rating - a.rating || b.reviews_count - a.reviews_count);
  }
  return items;
}

const SVG_ICONS = {
  star: `<svg width="14" height="14" viewBox="0 0 24 24" fill="#f5b942" stroke="#f5b942" stroke-width="1.5" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg>`,
  pin: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"></path><circle cx="12" cy="10" r="3"></circle></svg>`,
  clock: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>`,
  dot: `<svg width="8" height="8" viewBox="0 0 10 10" fill="currentColor" aria-hidden="true"><circle cx="5" cy="5" r="5"></circle></svg>`,
};

// Сервер отдаёт в stylist.photo адрес фото по id мастера: /api/stylists/<id>/photo
function getStylistPhoto(stylist) {
  return stylist.photo || "";
}

// <img> с фото мастера или, если фото нет, заглушка (инициалы)
function stylistPhotoTag(stylist, alt = "") {
  const src = getStylistPhoto(stylist);
  return src
    ? `<img src="${esc(src)}" alt="${esc(alt)}" />`
    : `<span class="photo-initials">${esc(stylist.initials || "")}</span>`;
}

function categoryWatermarkSvg(category) {
  const paths = {
    barber: `<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/><line x1="8.12" y1="8.12" x2="12" y2="12"/>`,
    bridal: `<path d="m2 4 3 12h14l3-12-6 7-4-7-4 7-6-7zm3 16h14"/>`,
    color: `<path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/>`,
    makeup: `<path d="M12 3l1.9 5.8H20l-4.9 3.6 1.9 5.8L12 14.6l-5 3.6 1.9-5.8L4 8.8h6.1z"/>`,
    women: `<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/>`,
  };
  return `<svg class="ad-thumb-svg" width="88" height="88" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[category] || paths.women}</svg>`;
}

function renderStylists() {
  const container = document.getElementById("stylists-grid");
  container.className = `olx-listings ${state.viewMode === "grid" ? "grid-mode" : "list-mode"}`;

  const items = getProcessedStylists();
  document.getElementById("listings-count").textContent = `Найдено: ${items.length}`;

  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state">
        <strong>Объявлений не найдено.</strong>
        <p>Попробуйте изменить поисковый запрос, рубрику или сбросить фильтр «Избранное».</p>
      </div>
    `;
    return;
  }

  container.innerHTML = items
    .map((s, index) => {
      const isFav = state.favorites.has(s.id);
      // рейтинг — только из настоящих отзывов; «ТОП» — от 3 отзывов со средней 4.8+
      const isNew = s.experience === "Новый мастер";
      const isTop = s.reviews_count >= 3 && s.rating >= 4.8;
      const ratingChip = s.reviews_count
        ? `${SVG_ICONS.star} ${s.rating.toFixed(1)} <small>(${s.reviews_count})</small>`
        : isNew
        ? "Новый мастер"
        : "";
      const statusHtml = s.is_available
        ? `<span class="ad-status free">${SVG_ICONS.dot} Свободен</span>`
        : `<span class="ad-status busy">${SVG_ICONS.dot} Занят</span>`;

      const servicesHtml = s.services
        .map(
          (svc) => `
            <div class="ad-svc-row">
              <span>${esc(svc.name)} <small style="color:var(--olx-soft);">(${svc.duration_min} мин)</small></span>
              <span class="ad-svc-price">${formatPrice(svc.price)}</span>
            </div>
          `
        )
        .join("");

      const nextSlotText = s.day_off_today
        ? `Сегодня выходной — запись на другие дни открыта`
        : !s.is_available
        ? `Сейчас перерыв (открыта запись на завтра)`
        : s.next_free_slot
        ? `Ближайшее окно сегодня: <strong>${esc(s.next_free_slot)}</strong> (${s.free_today_count} ${plural(s.free_today_count, "окно", "окна", "окон")})`
        : `На сегодня окна закончились — свободно завтра`;

      return `
        <article class="olx-ad-card">
          <div class="ad-thumb" style="--accent: ${esc(s.accent)};">
            ${
              getStylistPhoto(s)
                ? `<img class="ad-photo" src="${esc(getStylistPhoto(s))}" alt="${esc(s.name)}" loading="lazy" />`
                : categoryWatermarkSvg(s.category)
            }
            <div class="ad-scrim"></div>
            <div class="ad-thumb-top">
              ${isTop ? `<span class="ad-top-tag">ТОП</span>` : `<span></span>`}
              ${ratingChip ? `<span class="ad-rating">${ratingChip}</span>` : `<span></span>`}
            </div>
            <span class="ad-cat-label">${esc(s.category_label)}</span>
          </div>

          <div class="ad-body">
            <div>
              <div class="ad-head-row">
                <div class="ad-title-wrap">
                  <h3>${esc(s.name)}</h3>
                  <div class="ad-subtitle">${esc(s.title)} • ${esc(s.experience)}</div>
                </div>
                <div class="ad-price-col">
                  <div class="ad-price">от ${formatPrice(s.min_price)}</div>
                  ${statusHtml}
                </div>
              </div>

              <p class="ad-bio" style="margin-top:8px;">${esc(s.bio)}</p>
            </div>

            <div class="ad-services">
              ${servicesHtml}
            </div>

            <div class="ad-footer-row">
              <div class="ad-meta">
                <span>${SVG_ICONS.pin} ${esc(s.location)}</span>
                <span>${SVG_ICONS.clock} ${esc(s.work_hours)}</span>
                <span>${nextSlotText}</span>
              </div>

              <div class="ad-actions">
                <button
                  class="fav-btn ${isFav ? "active" : ""}"
                  data-fav-id="${s.id}"
                  type="button"
                  title="${isFav ? "Убрать из избранного" : "В избранное"}"
                >
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="${isFav ? "currentColor" : "none"}" stroke="currentColor" stroke-width="2">
                    <path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"></path>
                  </svg>
                </button>
                <button class="btn-olx-outline-sm profile-open-btn" data-stylist-id="${s.id}" type="button">
                  Работы и отзывы
                </button>
                <button class="btn-olx-primary book-open-btn" data-stylist-id="${s.id}" type="button">
                  Записаться
                </button>
              </div>
            </div>
          </div>
        </article>
      `;
    })
    .join("");

  container.querySelectorAll(".book-open-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.stylistId);
      const stylist = state.stylists.find((item) => item.id === id);
      if (stylist) openBookingModal(stylist);
    });
  });

  container.querySelectorAll(".profile-open-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const stylist = state.stylists.find((item) => item.id === Number(btn.dataset.stylistId));
      if (stylist && typeof openProfileModal === "function") openProfileModal(stylist);
    });
  });

  container.querySelectorAll(".fav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.favId);
      if (state.favorites.has(id)) {
        state.favorites.delete(id);
        showToast("Удалено из избранного");
      } else {
        state.favorites.add(id);
        showToast("Добавлено в избранное");
      }
      persistFavorites();
      renderStylists();
    });
  });
}

/* ---------- Booking Modal ---------- */

function openModal(id) {
  document.getElementById(id).classList.remove("hidden");
  document.body.style.overflow = "hidden";
}

function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
  document.body.style.overflow = "";
}

function isoToLocalDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

function getBookingDays(count = 7) {
  const base = new Date();
  const days = [];
  for (let i = 0; i < count; i++) {
    const d = new Date(base.getFullYear(), base.getMonth(), base.getDate() + i);
    days.push({ iso: toLocalIso(d), wd: RU_WEEKDAYS[d.getDay()], day: d.getDate(), month: RU_MONTHS[d.getMonth()] });
  }
  return days;
}

function formatWhen(iso, time) {
  if (!iso) return "—";
  const d = isoToLocalDate(iso);
  const base = `${RU_WEEKDAYS[d.getDay()]}, ${d.getDate()} ${RU_MONTHS[d.getMonth()]}`;
  return time ? `${base}, ${time}` : base;
}

// Маска телефона: +7 7XX XXX XX XX
function formatKzPhone(raw) {
  let d = raw.replace(/\D/g, "");
  if (raw.trim().startsWith("+7")) d = d.slice(1);
  else if (d.length === 11 && /^[78]/.test(d)) d = d.slice(1);
  d = d.slice(0, 10);
  if (!d) return "";
  const parts = [d.slice(0, 3), d.slice(3, 6), d.slice(6, 8), d.slice(8, 10)].filter(Boolean);
  return `+7 ${parts.join(" ")}`;
}

function phoneIsComplete(value) {
  return value.replace(/\D/g, "").length === 11;
}

async function openBookingModal(stylist, preselectServiceId = null) {
  const daysOff = new Set(stylist.days_off || []);
  const days = getBookingDays(14).map((d) => ({ ...d, off: daysOff.has(d.iso) }));
  // первый рабочий день (сегодня — только если мастер не на перерыве)
  const first = days.find((d, i) => !d.off && (i > 0 || stylist.is_available)) || days[1];
  state.booking = {
    stylist,
    serviceId: preselectServiceId,
    date: first.iso,
    time: null,
    promo: 0,
    days,
  };

  document.getElementById("booking-form-view").classList.remove("hidden");
  document.getElementById("booking-success-view").classList.add("hidden");
  document.getElementById("booking-error").classList.add("hidden");

  renderBookingServices();
  renderBookingMasters();
  renderBookingDates();
  updateBookingSummary();
  openModal("booking-modal");
  await loadAvailabilitySlots();
}

function renderBookingServices() {
  const container = document.getElementById("booking-services-list");
  const { stylist, serviceId } = state.booking;

  container.innerHTML = stylist.services
    .map(
      (svc) => `
      <button type="button" class="bk-service ${svc.id === serviceId ? "selected" : ""}" data-service-id="${svc.id}" aria-pressed="${svc.id === serviceId}">
        <span class="bk-service-info">
          <strong>${esc(svc.name)}</strong>
          <small>${svc.duration_min} мин</small>
        </span>
        <span class="bk-service-price">${formatPrice(svc.price)}</span>
      </button>`
    )
    .join("");

  container.querySelectorAll(".bk-service").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.serviceId);
      if (id === state.booking.serviceId) return;
      state.booking.serviceId = id;
      renderBookingServices();
      updateBookingSummary();
      // от длительности услуги зависит, какое время свободно
      loadAvailabilitySlots();
    });
  });
}

function renderBookingMasters() {
  const { stylist } = state.booking;
  document.getElementById("booking-masters-list").innerHTML = `
    <button type="button" class="bk-chip selected" aria-pressed="true">
      ${stylistPhotoTag(stylist)}
      ${esc(stylist.name)}
    </button>`;
}

function renderBookingDates() {
  const container = document.getElementById("booking-dates-list");
  container.innerHTML = state.booking.days
    .map(
      (d) => `
      <button type="button" class="bk-day ${d.iso === state.booking.date ? "selected" : ""} ${d.off ? "off" : ""}" data-date="${d.iso}" aria-pressed="${d.iso === state.booking.date}" ${d.off ? 'disabled title="Выходной"' : ""}>
        <span>${esc(d.wd)}</span>
        <strong>${d.day}</strong>
        <span>${d.off ? "выходной" : esc(d.month)}</span>
      </button>`
    )
    .join("");

  container.querySelectorAll(".bk-day:not(:disabled)").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.dataset.date === state.booking.date) return;
      state.booking.date = btn.dataset.date;
      state.booking.time = null;
      renderBookingDates();
      updateBookingSummary();
      await loadAvailabilitySlots();
    });
  });
}

function updateBookingSummary() {
  const { stylist, serviceId, date, time } = state.booking;
  const svc = stylist?.services.find((s) => s.id === serviceId);
  document.getElementById("sum-service").textContent = svc ? svc.name : "—";
  document.getElementById("sum-master").textContent = stylist ? stylist.name : "—";
  document.getElementById("sum-when").textContent = formatWhen(date, time);
  const totalEl = document.getElementById("sum-total");
  if (svc && time && state.booking.promo > 0) {
    const discounted = Math.floor((svc.price * (100 - state.booking.promo)) / 100 / 100) * 100;
    totalEl.innerHTML = `<s class="bk-old-price">${formatPrice(svc.price)}</s> ${formatPrice(discounted)}
      <small class="bk-promo-note">−${state.booking.promo}% тихие часы</small>`;
  } else {
    totalEl.textContent = svc ? formatPrice(svc.price) : "—";
  }

  const name = document.getElementById("client-name").value.trim();
  const phone = document.getElementById("client-phone").value;
  const ready = Boolean(svc && date && time && name.length >= 2 && phoneIsComplete(phone));
  document.getElementById("submit-booking-btn").disabled = !ready;
}

let availabilitySeq = 0;

async function loadAvailabilitySlots() {
  const grid = document.getElementById("booking-slots-grid");
  const hint = document.getElementById("slot-availability-hint");
  const seq = ++availabilitySeq;
  grid.innerHTML = `<div class="bk-loading">Загрузка свободного времени…</div>`;
  hint.textContent = "";
  hint.className = "bk-hint";

  try {
    const svcParam = state.booking.serviceId ? `&service_id=${state.booking.serviceId}` : "";
    const data = await apiFetch(
      `/api/stylists/${state.booking.stylist.id}/availability?date=${encodeURIComponent(state.booking.date)}${svcParam}`
    );
    if (seq !== availabilitySeq) return; // пользователь уже выбрал другой день
    const freeSlots = data.slots.filter((s) => s.is_free);
    if (!state.booking.serviceId) {
      hint.textContent = "Сначала выберите услугу — свободное время зависит от её длительности";
    }
    if (data.day_off) {
      hint.textContent = "У мастера выходной — выберите другой день";
      hint.classList.add("warn");
    } else if (data.paused_this_day) {
      hint.textContent = "Сегодня у мастера перерыв — выберите другой день";
      hint.classList.add("warn");
    } else if (freeSlots.length === 0) {
      hint.textContent = "На этот день нет свободного времени — выберите другой день";
      hint.classList.add("warn");
    }

    if (state.booking.time && !freeSlots.some((s) => s.time === state.booking.time)) {
      state.booking.time = null;
    }
    const chosen = data.slots.find((s) => s.time === state.booking.time);
    state.booking.promo = chosen ? chosen.promo_percent || 0 : 0;

    grid.innerHTML = data.slots
      .map(
        (slot) => `
        <button
          type="button"
          class="bk-time ${slot.time === state.booking.time ? "selected" : ""} ${slot.is_free && slot.promo_percent ? "promo" : ""}"
          data-time="${esc(slot.time)}"
          data-promo="${slot.promo_percent || 0}"
          title="${esc(slot.is_free ? `${slot.time}–${slot.end}` : slot.status_label)}"
          ${slot.is_free ? "" : "disabled"}
        >${esc(slot.time)}${slot.is_free && slot.promo_percent ? `<small>−${slot.promo_percent}%</small>` : ""}</button>`
      )
      .join("");

    grid.querySelectorAll(".bk-time:not(:disabled)").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.booking.time = btn.dataset.time;
        state.booking.promo = Number(btn.dataset.promo || 0);
        grid.querySelectorAll(".bk-time").forEach((b) => b.classList.toggle("selected", b === btn));
        updateBookingSummary();
      });
    });
    updateBookingSummary();
  } catch (err) {
    if (seq !== availabilitySeq) return;
    grid.innerHTML = `<div class="alert-error">${esc(err.message)}</div>`;
  }
}

function setupBookingInputs() {
  const phone = document.getElementById("client-phone");
  phone.addEventListener("focus", () => {
    if (!phone.value) phone.value = "+7 ";
  });
  phone.addEventListener("blur", () => {
    if (phone.value.trim() === "+7") phone.value = "";
  });
  phone.addEventListener("input", () => {
    const raw = phone.value;
    // при стирании до «+7» оставляем префикс, чтобы было удобно вводить заново
    phone.value = raw.replace(/\D/g, "").length <= 1 && raw.startsWith("+7") ? "+7 " : formatKzPhone(raw);
    updateBookingSummary();
  });
  document.getElementById("client-name").addEventListener("input", updateBookingSummary);
}

async function handleBookingSubmit(e) {
  e.preventDefault();
  const errorBox = document.getElementById("booking-error");
  const submitBtn = document.getElementById("submit-booking-btn");
  errorBox.classList.add("hidden");

  const showError = (msg) => {
    errorBox.textContent = msg;
    errorBox.classList.remove("hidden");
  };

  const clientName = document.getElementById("client-name").value.trim();
  const clientPhone = document.getElementById("client-phone").value.trim();
  if (!state.booking.serviceId) return showError("Выберите услугу.");
  if (!state.booking.time) return showError("Выберите свободное время (или другой день).");
  if (clientName.length < 2) return showError("Укажите ваше имя.");
  if (!phoneIsComplete(clientPhone)) return showError("Укажите телефон полностью: +7 7XX XXX XX XX.");
  if (!document.getElementById("client-consent").checked)
    return showError("Отметьте согласие на обработку имени и телефона — без него запись невозможна.");

  submitBtn.disabled = true;
  submitBtn.textContent = "Записываем…";
  try {
    const res = await apiFetch("/api/bookings", {
      method: "POST",
      body: JSON.stringify({
        stylist_id: state.booking.stylist.id,
        service_id: state.booking.serviceId,
        booking_date: state.booking.date,
        booking_time: state.booking.time,
        client_name: clientName,
        client_phone: clientPhone,
        note: "",
        consent: true,
      }),
    });

    const b = res.booking;
    document.getElementById("booking-form-view").classList.add("hidden");
    document.getElementById("booking-success-view").classList.remove("hidden");
    document.getElementById("booking-success-msg").textContent = res.message;
    document.getElementById("ticket-code").textContent = b.booking_code;
    document.getElementById("ticket-details").innerHTML = `
      <div class="ticket-row"><span>Стилист:</span><strong>${esc(b.stylist_name)}</strong></div>
      <div class="ticket-row"><span>Адрес:</span><strong>${esc(b.stylist_location)}</strong></div>
      <div class="ticket-row"><span>Услуга:</span><strong>${esc(b.service_name)}</strong></div>
      <div class="ticket-row"><span>Стоимость:</span><strong>${
        b.discount_pct
          ? `<s class="bk-old-price">${formatPrice(b.base_price)}</s> ${formatPrice(b.price)} <small class="bk-promo-note">−${b.discount_pct}% · ${esc(b.discount_reason)}</small>`
          : formatPrice(b.price)
      }</strong></div>
      <div class="ticket-row"><span>Дата и время:</span><strong>${esc(formatWhen(b.booking_date, b.booking_time))}–${esc(b.end_time)}</strong></div>
      <div class="ticket-row"><span>Статус:</span><strong style="color:var(--emerald);">${esc(b.status_label)}</strong></div>
    `;
    // запоминаем код и телефон — чтобы в «Моя запись» не вводить заново
    localStorage.setItem("sayram_last_booking", JSON.stringify({ code: b.booking_code, phone: clientPhone }));
    document.getElementById("booking-form").reset();
    await loadStylists();
    if (state.stylistToken) {
      await loadStylistDashboard().catch(() => {});
    }
  } catch (err) {
    showError(err.message);
    await loadAvailabilitySlots();
  } finally {
    submitBtn.textContent = "Записаться";
    updateBookingSummary();
  }
}

/* ---------- FAQs ---------- */

async function loadFaqs() {
  const data = await apiFetch("/api/faqs");
  state.faqs = data.faqs || [];
  renderFaqs();
}

function renderFaqs() {
  const list = document.getElementById("faq-list");
  list.innerHTML = state.faqs
    .map(
      (f, idx) => `
      <div class="faq-item ${idx === 0 ? "open" : ""}">
        <button class="faq-trigger" type="button">
          <div>
            <span class="faq-topic">${esc(f.topic)}</span>
            <div>${esc(f.question)}</div>
          </div>
          <span class="faq-chevron">+</span>
        </button>
        <div class="faq-answer">${esc(f.answer)}</div>
      </div>
    `
    )
    .join("");

  list.querySelectorAll(".faq-trigger").forEach((btn) => {
    btn.addEventListener("click", () => {
      btn.closest(".faq-item").classList.toggle("open");
    });
  });
}

async function handleAskSubmit(e) {
  e.preventDefault();
  const name = document.getElementById("ask-name").value.trim();
  const topic = document.getElementById("ask-topic").value;
  const question = document.getElementById("ask-question").value.trim();

  try {
    await apiFetch("/api/faqs", {
      method: "POST",
      body: JSON.stringify({ asked_by: name || "Гость", topic, question }),
    });
    document.getElementById("ask-form").reset();
    await loadFaqs();
    showToast("Спасибо! Вопрос отправлен салону — он появится на сайте вместе с ответом.");
  } catch (err) {
    showToast(err.message);
  }
}

/* ---------- Private Isolated Stylist Cabinet ---------- */

async function performStylistLogin(username, pin) {
  const errBox = document.getElementById("login-error");
  errBox.classList.add("hidden");
  try {
    const data = await apiFetch("/api/stylist/login", {
      method: "POST",
      body: JSON.stringify({ username, pin }),
    });
    state.stylistToken = data.token;
    state.currentStylist = data.stylist;
    localStorage.setItem("sayram_stylist_token", data.token);
    updateCabinetHeaderBtn();
    await loadStylistDashboard();
    showToast(`Добро пожаловать, ${data.stylist.name}!`);
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
}

function updateCabinetHeaderBtn() {
  const label = document.getElementById("cabinet-btn-label");
  if (state.currentStylist) {
    label.textContent = state.currentStylist.name.split(" ")[0];
  } else {
    label.textContent = "Кабинет мастера";
  }
}

async function loadStylistDashboard() {
  if (!state.stylistToken) {
    showCabinetLoginView();
    return;
  }
  try {
    const [meRes, bookingsRes, expensesRes] = await Promise.all([
      apiFetch("/api/stylist/me"),
      apiFetch("/api/stylist/bookings"),
      apiFetch("/api/stylist/expenses"),
    ]);
    state.currentStylist = meRes.stylist;
    updateCabinetHeaderBtn();
    renderStylistDashboard(meRes.stylist, bookingsRes.bookings, expensesRes.expenses || []);
  } catch (err) {
    state.stylistToken = "";
    state.currentStylist = null;
    localStorage.removeItem("sayram_stylist_token");
    updateCabinetHeaderBtn();
    showCabinetLoginView();
  }
}

function showCabinetLoginView() {
  document.getElementById("cabinet-login-view").classList.remove("hidden");
  document.getElementById("cabinet-register-view").classList.add("hidden");
  document.getElementById("cabinet-dashboard-view").classList.add("hidden");
  togglePinForm(false); // при выходе форма смены PIN не должна остаться открытой
  if (typeof switchDashTab === "function") switchDashTab("main");
}

/* ---------- Добавление мастера из «Кабинета мастера» (нужен PIN салона) ---------- */

let registerForm = null;

function showCabinetRegisterView() {
  document.getElementById("cabinet-login-view").classList.add("hidden");
  document.getElementById("cabinet-dashboard-view").classList.add("hidden");
  document.getElementById("cabinet-register-view").classList.remove("hidden");
  registerForm.reset();
  registerForm.focus();
  document.querySelector("#cabinet-modal .modal-panel").scrollTop = 0;
}

function setupRegisterForm() {
  registerForm = MasterForm.mount(document.getElementById("register-form-root"), {
    withSalonPin: true,
    toast: showToast,
    onCancel: showCabinetLoginView,
    onCreated: async (stylist, creds) => {
      // сразу входим в кабинет нового мастера и обновляем список на сайте
      await performStylistLogin(creds.username, creds.pin);
      await loadStylists();
      showToast(`${creds.message}. Логин: ${creds.username}, PIN: ${creds.pin}`);
    },
  });
  document.getElementById("open-register-btn").addEventListener("click", showCabinetRegisterView);
  document.getElementById("register-back-btn").addEventListener("click", showCabinetLoginView);
}

/* ---------- Смена PIN мастером ---------- */

function togglePinForm(open) {
  const form = document.getElementById("pin-form");
  form.classList.toggle("hidden", !open);
  document.getElementById("open-pin-btn").classList.toggle("hidden", open);
  document.getElementById("pin-error").classList.add("hidden");
  if (open) {
    form.reset();
    document.getElementById("pin-current").focus();
  }
}

function setupPinForm() {
  ["pin-current", "pin-new", "pin-repeat"].forEach((id) => {
    const input = document.getElementById(id);
    input.addEventListener("input", () => {
      input.value = input.value.replace(/\D/g, "").slice(0, 4);
    });
  });
  document.getElementById("open-pin-btn").addEventListener("click", () => togglePinForm(true));
  document.getElementById("pin-cancel").addEventListener("click", () => togglePinForm(false));

  document.getElementById("pin-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("pin-error");
    const showError = (msg) => {
      errEl.textContent = msg;
      errEl.classList.remove("hidden");
    };
    errEl.classList.add("hidden");

    const current = document.getElementById("pin-current").value;
    const next = document.getElementById("pin-new").value;
    const repeat = document.getElementById("pin-repeat").value;
    if (current.length !== 4) return showError("Введите текущий PIN (4 цифры)");
    if (next.length !== 4) return showError("Новый PIN должен состоять из 4 цифр");
    if (next !== repeat) return showError("Новый PIN и повтор не совпадают");

    const submit = document.getElementById("pin-submit");
    submit.disabled = true;
    try {
      const res = await apiFetch("/api/stylist/pin", {
        method: "POST",
        body: JSON.stringify({ current_pin: current, new_pin: next }),
      });
      togglePinForm(false);
      showToast(res.message);
    } catch (err) {
      showError(err.message);
    } finally {
      submit.disabled = false;
    }
  });
}

function renderStylistDashboard(stylist, bookings, expenses = []) {
  document.getElementById("cabinet-login-view").classList.add("hidden");
  document.getElementById("cabinet-register-view").classList.add("hidden");
  document.getElementById("cabinet-dashboard-view").classList.remove("hidden");

  document.getElementById("dash-profile-info").innerHTML = `
    <div class="avatar" style="--accent: ${esc(stylist.accent)};">
      ${stylistPhotoTag(stylist, stylist.name)}
    </div>
    <div>
      <strong style="font-size:1.02rem;">${esc(stylist.name)}</strong>
      <div style="font-size:0.8rem;color:var(--olx-muted);">${esc(stylist.title)} • @${esc(stylist.username)}</div>
    </div>
  `;

  const statusBtn = document.getElementById("toggle-availability-btn");
  if (stylist.is_available) {
    statusBtn.className = "btn-status free";
    statusBtn.innerHTML = `${SVG_ICONS.dot} Свободен (принимаю)`;
  } else {
    statusBtn.className = "btn-status busy";
    statusBtn.innerHTML = `${SVG_ICONS.dot} Занят (перерыв)`;
  }

  document.getElementById("isolation-banner-text").textContent =
    `Приватность включена: показаны только клиенты мастера ${stylist.name}. Клиенты остальных стилистов полностью скрыты на сервере.`;

  const activeBookings = bookings.filter((b) => b.status !== "cancelled");
  const confirmedCount = bookings.filter((b) => b.status === "confirmed").length;
  const totalRevenue = activeBookings.reduce((sum, b) => sum + (b.price || 0), 0);
  const totalExpenses = expenses.reduce((sum, e) => sum + (e.amount || 0), 0);
  const netProfit = totalRevenue - totalExpenses;

  document.getElementById("dash-stats").innerHTML = `
    <div class="dash-stat-box">
      <strong>${bookings.length} (${confirmedCount} акт.)</strong>
      <span>Записи</span>
    </div>
    <div class="dash-stat-box">
      <strong>${formatPrice(totalRevenue)}</strong>
      <span>Выручка</span>
    </div>
    <div class="dash-stat-box">
      <strong style="color:var(--rose);">${formatPrice(totalExpenses)}</strong>
      <span>Расходы</span>
    </div>
    <div class="dash-stat-box">
      <strong style="color:${netProfit >= 0 ? "var(--emerald)" : "var(--rose)"};">${formatPrice(netProfit)}</strong>
      <span>Чистая прибыль</span>
    </div>
  `;

  state.finance.bookings = bookings;
  state.finance.expenses = expenses;
  renderFinanceReport();
  loadStylistAnalytics();
  if (typeof onDashboardRendered === "function") onDashboardRendered(stylist);

  renderStylistExpenses(expenses, totalExpenses);

  const listEl = document.getElementById("dash-bookings-list");
  if (!bookings.length) {
    listEl.innerHTML = `
      <div class="empty-state">
        <strong>Пока нет записанных к вам клиентов.</strong>
        <p>Как только клиент запишется именно к вам, он появится здесь.</p>
      </div>
    `;
    return;
  }

  const statusLabels = {
    confirmed: { text: "Принято", cls: "badge-emerald" },
    completed: { text: "Выполнено", cls: "badge-gold" },
    cancelled: { text: "Отменено", cls: "badge-rose" },
  };

  listEl.innerHTML = bookings
    .map((b) => {
      const badge = statusLabels[b.status] || statusLabels.confirmed;
      return `
        <div class="client-row">
          <div class="client-info">
            <strong>${esc(b.client_name)} • <span style="color:var(--olx-teal);">${esc(b.client_phone)}</span></strong>
            <div class="client-meta">
              ${esc(b.booking_code)} • ${esc(b.booking_date)} ${esc(b.booking_time)}${b.duration_min ? `–${endTime(b.booking_time, b.duration_min)}` : ""} • ${esc(b.service_name)} (${formatPrice(b.price)}${b.discount_pct ? `, скидка ${b.discount_pct}%` : ""})
            </div>
            ${b.status === "cancelled" && b.cancelled_by === "client" ? `<div class="client-meta">Клиент отменил запись сам</div>` : ""}
            ${b.status === "cancelled" && b.cancelled_by !== "client" ? `<div class="client-meta">Отменено вами — сообщите клиенту через WhatsApp</div>` : ""}
            ${b.note ? `<div class="client-meta">Комментарий: ${esc(b.note)}</div>` : ""}
          </div>
          <div class="client-actions">
            <span class="badge ${badge.cls}">${badge.text}</span>
            ${clientWhatsAppLink(b)}
            ${
              b.status === "confirmed"
                ? `
                  ${visitStarted(b) ? `<button class="mini-btn done" data-booking-id="${b.id}" data-status="completed" type="button">Выполнено</button>` : ""}
                  <button class="mini-btn cancel" data-booking-id="${b.id}" data-status="cancelled" type="button">Отменить</button>
                `
                : ""
            }
          </div>
        </div>
      `;
    })
    .join("");

  listEl.querySelectorAll(".mini-btn[data-status]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const cancelling = btn.dataset.status === "cancelled";
      if (cancelling && !confirm("Отменить запись? Клиенту нужно будет сообщить об этом.")) return;
      try {
        await apiFetch(`/api/stylist/bookings/${btn.dataset.bookingId}`, {
          method: "PATCH",
          body: JSON.stringify({ status: btn.dataset.status }),
        });
        await loadStylistDashboard();
        await loadStylists();
        showToast(cancelling ? "Запись отменена. Сообщите клиенту — кнопка WhatsApp рядом с записью." : "Статус записи обновлён");
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

/** Визит уже начался — только тогда его можно отметить выполненным (так же проверяет сервер). */
function visitStarted(b) {
  return `${b.booking_date}T${b.booking_time}` <= `${toLocalIso(new Date())}T${new Date().toTimeString().slice(0, 5)}`;
}

/** Кнопка «WhatsApp» с готовым текстом для клиента: напоминание или сообщение об отмене. */
function clientWhatsAppLink(b) {
  let digits = String(b.client_phone || "").replace(/\D/g, "");
  if (digits.length === 11 && digits.startsWith("8")) digits = "7" + digits.slice(1);
  if (digits.length === 10) digits = "7" + digits;
  if (digits.length !== 11) return "";
  const when = `${b.booking_date} ${b.booking_time}`;
  let text;
  if (b.status === "cancelled") {
    if (b.cancelled_by === "client") return "";
    text = `Здравствуйте, ${b.client_name}! К сожалению, ваша запись ${b.booking_code} на ${when} (${b.service_name}) в SAYRAM STYLE отменена. Напишите, пожалуйста, — подберём другое удобное время.`;
  } else if (b.status === "confirmed") {
    text = `Здравствуйте, ${b.client_name}! Напоминаем о записи ${b.booking_code} на ${when} (${b.service_name}) в SAYRAM STYLE. Ждём вас!`;
  } else {
    return "";
  }
  const href = `https://wa.me/${digits}?text=${encodeURIComponent(text)}`;
  return `<a class="mini-btn wa" href="${esc(href)}" target="_blank" rel="noopener">WhatsApp</a>`;
}

function endTime(start, minutes) {
  const [h, m] = start.split(":").map(Number);
  const total = h * 60 + m + Number(minutes || 0);
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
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

function summarizeFinance(bookings, expenses, from, to) {
  const inRange = (d) => d >= from && d <= to;
  let earned = 0;
  let expected = 0;
  let doneCount = 0;
  for (const b of bookings) {
    if (!inRange(b.booking_date || "")) continue;
    if (b.status === "completed") {
      earned += b.price || 0;
      doneCount += 1;
    } else if (b.status === "confirmed") {
      expected += b.price || 0;
    }
  }
  const spent = expenses
    .filter((e) => inRange(e.expense_date || ""))
    .reduce((sum, e) => sum + (e.amount || 0), 0);
  return { earned, expected, spent, profit: earned - spent, doneCount };
}

const MONTH_NAMES = [
  "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
  "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
];

function renderFinanceReport() {
  const { period, bookings, expenses } = state.finance;

  document.querySelectorAll("#finance-periods .finance-period").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.period === period);
  });

  const { from, to } = getPeriodRange(period);
  const s = summarizeFinance(bookings, expenses, from, to);
  const profitColor = s.profit >= 0 ? "var(--emerald)" : "var(--rose)";

  document.getElementById("finance-cards").innerHTML = `
    <div class="dash-stat-box">
      <strong style="color:var(--emerald);">${formatPrice(s.earned)}</strong>
      <span>Заработано (${s.doneCount} выполн.)</span>
    </div>
    <div class="dash-stat-box">
      <strong>${formatPrice(s.expected)}</strong>
      <span>Ожидается</span>
    </div>
    <div class="dash-stat-box">
      <strong style="color:var(--rose);">${formatPrice(s.spent)}</strong>
      <span>Расходы</span>
    </div>
    <div class="dash-stat-box">
      <strong style="color:${profitColor};">${formatPrice(s.profit)}</strong>
      <span>Прибыль</span>
    </div>
  `;

  // Помесячная разбивка: все месяцы, где были выполненные записи или расходы
  const months = new Set();
  bookings.forEach((b) => {
    if (b.status === "completed" && b.booking_date) months.add(b.booking_date.slice(0, 7));
  });
  expenses.forEach((e) => {
    if (e.expense_date) months.add(e.expense_date.slice(0, 7));
  });
  const sorted = [...months].sort().reverse();

  const body = document.getElementById("finance-months");
  if (!sorted.length) {
    body.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--olx-muted);">Пока нет выполненных записей и расходов</td></tr>`;
    return;
  }

  body.innerHTML = sorted
    .map((ym) => {
      const [y, m] = ym.split("-");
      const last = new Date(Number(y), Number(m), 0).getDate();
      const r = summarizeFinance(bookings, expenses, `${ym}-01`, `${ym}-${String(last).padStart(2, "0")}`);
      return `
        <tr>
          <td>${MONTH_NAMES[Number(m) - 1]} ${y}</td>
          <td>${formatPrice(r.earned)}</td>
          <td class="neg">${formatPrice(r.spent)}</td>
          <td class="${r.profit >= 0 ? "pos" : "neg"}"><strong>${formatPrice(r.profit)}</strong></td>
        </tr>
      `;
    })
    .join("");
}

/* ---------- Личная аналитика мастера ---------- */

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

function formatRuDate(iso) {
  if (!iso) return "";
  const [y, m, d] = iso.split("-");
  return `${Number(d)} ${RU_MONTHS[Number(m) - 1]} ${y}`;
}

function changeBadge(cur, prev, { invert = false } = {}) {
  if (!prev && !cur) return `<span class="an-delta flat">—</span>`;
  if (!prev) {
    const good = invert ? cur < 0 : cur > 0;
    return `<span class="an-delta ${good ? "up" : "down"}">${cur > 0 ? "▲" : "▼"} было 0</span>`;
  }
  const diff = Math.round(((cur - prev) / Math.abs(prev)) * 100);
  if (diff === 0) return `<span class="an-delta flat">0%</span>`;
  const good = invert ? diff < 0 : diff > 0;
  return `<span class="an-delta ${good ? "up" : "down"}">${diff > 0 ? "▲" : "▼"} ${Math.abs(diff)}%</span>`;
}

function renderColumns(items, labelKey, valueKey, titleFn) {
  if (items.every((i) => !i[valueKey])) return `<div class="owner-empty">Нет записей за этот период</div>`;
  const max = Math.max(...items.map((i) => i[valueKey]), 1);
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

let stylistAnalyticsSeq = 0;

async function loadStylistAnalytics() {
  if (!state.stylistToken) return;
  const period = state.finance.period;
  const params = new URLSearchParams();
  if (period !== "all") {
    const { from, to } = getPeriodRange(period);
    params.set("from", from);
    params.set("to", to);
  }
  const seq = ++stylistAnalyticsSeq;
  try {
    const data = await apiFetch(`/api/stylist/analytics?${params.toString()}`);
    if (seq === stylistAnalyticsSeq) renderStylistAnalytics(data);
  } catch (err) {
    if (seq === stylistAnalyticsSeq) showToast(err.message);
  }
}

function renderStylistAnalytics(a) {
  const c = a.current;
  const p = a.previous;
  document.getElementById("sa-prev-label").textContent =
    `${formatRuDate(a.from)} — ${formatRuDate(a.to)}  против  ${formatRuDate(p.from)} — ${formatRuDate(p.to)}`;

  const occ = a.occupancy[0] || { booked: 0, slots: 0, percent: 0 };
  const cards = [
    { label: "Заработано", cur: formatPrice(c.revenue), prev: formatPrice(p.revenue), badge: changeBadge(c.revenue, p.revenue) },
    { label: "Пришло клиентов", cur: c.visits, prev: p.visits, badge: changeBadge(c.visits, p.visits) },
    { label: "Прибыль", cur: formatPrice(c.profit), prev: formatPrice(p.profit), badge: changeBadge(c.profit, p.profit) },
    { label: "Средний чек", cur: formatPrice(c.avg_check), prev: formatPrice(p.avg_check), badge: changeBadge(c.avg_check, p.avg_check) },
    { label: "Загрузка", cur: `${occ.percent}%`, prev: `${Math.round((occ.busy_minutes || 0) / 6) / 10} ч из ${occ.slots} ч`, prevLabel: "занято", badge: "" },
    {
      label: "Доля отмен",
      cur: `${c.cancel_rate}%`,
      prev: `${p.cancel_rate}%`,
      badge: changeBadge(c.cancel_rate, p.cancel_rate, { invert: true }),
    },
  ];
  document.getElementById("sa-compare").innerHTML = cards
    .map(
      (k) => `
      <div class="owner-kpi">
        <span>${k.label}</span>
        <strong>${k.cur} ${k.badge}</strong>
        <small>${k.prevLabel || "было"}: ${k.prev}</small>
      </div>`
    )
    .join("");

  document.getElementById("sa-insights").innerHTML = a.insights.length
    ? `<h3 class="owner-subtitle">Подсказки</h3><ul>${a.insights.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`
    : "";

  const services = a.top_services || [];
  const maxSvc = Math.max(...services.map((s) => s.revenue), 1);
  document.getElementById("sa-services").innerHTML = services.length
    ? services
        .map(
          (s) => `
        <div class="owner-bar-row">
          <div class="owner-bar-label">
            <span>${esc(s.name)}</span>
            <strong>${formatPrice(s.revenue)} <small>· ${s.count} раз</small></strong>
          </div>
          <div class="owner-bar-track"><div class="owner-bar-fill" style="width:${Math.max(3, (s.revenue / maxSvc) * 100)}%"></div></div>
        </div>`
        )
        .join("")
    : `<div class="owner-empty">Нет выполненных визитов за этот период</div>`;

  const cl = a.clients;
  const newPct = cl.total ? Math.round((cl.new / cl.total) * 100) : 0;
  document.getElementById("sa-clients").innerHTML = `
    <div class="an-client-split">
      <div><strong>${cl.total}</strong><span>всего</span></div>
      <div><strong>${cl.new}</strong><span>новые</span></div>
      <div><strong>${cl.returning}</strong><span>постоянные</span></div>
    </div>
    <div class="an-split-bar" title="Новые ${newPct}% / постоянные ${100 - newPct}%">
      <div style="width:${cl.total ? newPct : 0}%"></div>
    </div>`;

  document.getElementById("sa-top-clients").innerHTML = a.top_clients.length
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

  document.getElementById("sa-weekdays").innerHTML = renderColumns(
    a.weekdays,
    "day",
    "bookings",
    (w) => `${w.day}: ${recordsLabel(w.bookings)}, доход ${formatPrice(w.revenue)}`
  );
  document.getElementById("sa-hours").innerHTML = renderColumns(
    a.hours,
    "time",
    "bookings",
    (h) => `${h.time}: ${recordsLabel(h.bookings)}`
  );
}

const EXPENSE_PRESETS = [
  { title: "Краска для волос", category: "Материалы", amount: 4500 },
  { title: "Окислитель", category: "Материалы", amount: 2500 },
  { title: "Шампунь и бальзам", category: "Материалы", amount: 6000 },
  { title: "Лак и средства для укладки", category: "Материалы", amount: 3500 },
  { title: "Косметика для макияжа", category: "Материалы", amount: 15000 },
  { title: "Гель-лак", category: "Материалы", amount: 3000 },
  { title: "Ресницы и клей", category: "Материалы", amount: 7000 },
  { title: "Одноразовые полотенца и перчатки", category: "Материалы", amount: 4000 },
  { title: "Аренда кресла", category: "Аренда", amount: 80000 },
  { title: "Аренда кабинета", category: "Аренда", amount: 150000 },
  { title: "Коммунальные услуги", category: "Аренда", amount: 15000 },
  { title: "Фен", category: "Инструменты", amount: 25000 },
  { title: "Плойка / утюжок", category: "Инструменты", amount: 20000 },
  { title: "Ножницы", category: "Инструменты", amount: 18000 },
  { title: "Кисти для макияжа", category: "Инструменты", amount: 12000 },
  { title: "Заточка инструментов", category: "Инструменты", amount: 3000 },
  { title: "Реклама в Instagram", category: "Реклама", amount: 10000 },
  { title: "Фотосессия работ", category: "Реклама", amount: 20000 },
  { title: "Визитки", category: "Реклама", amount: 5000 },
  { title: "Такси / транспорт", category: "Прочее", amount: 2000 },
  { title: "Обучение / курсы", category: "Прочее", amount: 50000 },
];

function getExpenseSuggestions(query) {
  const q = query.trim().toLowerCase();
  const seen = new Set();
  const recent = [];
  for (const e of state.finance.expenses) {
    const key = (e.title || "").trim().toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    recent.push({ title: e.title.trim(), category: e.category, amount: e.amount, recent: true });
  }
  const presets = EXPENSE_PRESETS.filter((p) => !seen.has(p.title.toLowerCase()));
  const match = (item) => !q || item.title.toLowerCase().includes(q);
  return {
    recent: recent.filter(match).slice(0, 6),
    presets: presets.filter(match),
  };
}

function setupExpenseSuggest() {
  const input = document.getElementById("expense-title");
  const box = document.getElementById("expense-suggest");
  const categorySelect = document.getElementById("expense-category");
  let items = [];
  let activeIndex = -1;

  const close = () => {
    box.classList.add("hidden");
    activeIndex = -1;
  };

  const choose = (item) => {
    input.value = item.title;
    if ([...categorySelect.options].some((o) => o.value === item.category)) {
      categorySelect.value = item.category;
    }
    const amountInput = document.getElementById("expense-amount");
    if (item.amount) amountInput.value = item.amount;
    close();
    amountInput.focus();
    amountInput.select();
  };

  const highlight = () => {
    box.querySelectorAll(".expense-suggest-item").forEach((el, i) => {
      el.classList.toggle("active", i === activeIndex);
      if (i === activeIndex) el.scrollIntoView({ block: "nearest" });
    });
  };

  const open = () => {
    const { recent, presets } = getExpenseSuggestions(input.value);
    items = [...recent, ...presets];
    activeIndex = -1;
    if (!items.length) {
      close();
      return;
    }
    let idx = 0;
    const renderGroup = (label, list) =>
      list.length
        ? `<div class="expense-suggest-group">${label}</div>` +
          list
            .map(
              (item) => `
                <button type="button" class="expense-suggest-item" data-index="${idx++}" role="option">
                  <span>${esc(item.title)}</span>
                  <small>${item.amount ? formatPrice(item.amount) + " • " : ""}${esc(item.category)}</small>
                </button>`
            )
            .join("")
        : "";
    box.innerHTML = renderGroup("Ваши прошлые расходы", recent) + renderGroup("Частые расходы", presets);
    box.classList.remove("hidden");
  };

  input.addEventListener("focus", open);
  input.addEventListener("click", open);
  input.addEventListener("input", open);

  input.addEventListener("keydown", (e) => {
    if (box.classList.contains("hidden")) {
      if (e.key === "ArrowDown") open();
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      activeIndex = (activeIndex + 1) % items.length;
      highlight();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      activeIndex = (activeIndex - 1 + items.length) % items.length;
      highlight();
    } else if (e.key === "Enter" && activeIndex >= 0) {
      e.preventDefault();
      choose(items[activeIndex]);
    } else if (e.key === "Escape" || e.key === "Tab") {
      close();
    }
  });

  // mousedown, чтобы выбор срабатывал раньше, чем поле потеряет фокус
  box.addEventListener("mousedown", (e) => {
    const btn = e.target.closest(".expense-suggest-item");
    if (!btn) return;
    e.preventDefault();
    choose(items[Number(btn.dataset.index)]);
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".expense-title-field")) close();
  });
}

function renderStylistExpenses(expenses, totalExpenses) {
  const totalBadge = document.getElementById("dash-expenses-total");
  if (totalBadge) totalBadge.textContent = formatPrice(totalExpenses);

  const dateInput = document.getElementById("expense-date");
  if (dateInput && !dateInput.value) {
    dateInput.value = new Date().toISOString().slice(0, 10);
  }

  const listEl = document.getElementById("dash-expenses-list");
  if (!expenses.length) {
    listEl.innerHTML = `
      <div class="empty-state">
        <strong>Расходов пока нет.</strong>
        <p>Добавляйте траты на материалы, аренду или инструменты, чтобы видеть чистую прибыль.</p>
      </div>
    `;
    return;
  }

  listEl.innerHTML = expenses
    .map(
      (e) => `
      <div class="client-row">
        <div class="client-info">
          <strong>${esc(e.title)} • <span style="color:var(--rose);">−${formatPrice(e.amount)}</span></strong>
          <div class="client-meta">
            ${esc(e.category)} • ${esc(e.expense_date)}
          </div>
          ${e.note ? `<div class="client-meta">Комментарий: ${esc(e.note)}</div>` : ""}
        </div>
        <div class="client-actions">
          <button class="mini-btn cancel" data-delete-expense-id="${e.id}" type="button">Удалить</button>
        </div>
      </div>
    `
    )
    .join("");

  listEl.querySelectorAll("[data-delete-expense-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await apiFetch(`/api/stylist/expenses/${btn.dataset.deleteExpenseId}`, {
          method: "DELETE",
        });
        await loadStylistDashboard();
        showToast("Расход удалён");
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

/* ---------- Init & Event Wiring ---------- */

function wireEvents() {
  document.getElementById("category-pills").addEventListener("click", (e) => {
    const btn = e.target.closest(".olx-cat-card");
    if (!btn) return;
    document.querySelectorAll("#category-pills .olx-cat-card").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    state.category = btn.dataset.category;
    loadStylists();
  });

  document.getElementById("search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    state.query = document.getElementById("search-input").value;
    loadStylists();
    document.getElementById("listings-section").scrollIntoView({ behavior: "smooth" });
  });

  let searchTimer;
  document.getElementById("search-input").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.query = e.target.value;
      loadStylists();
    }, 180);
  });

  document.getElementById("available-only-toggle").addEventListener("change", (e) => {
    state.availableOnly = e.target.checked;
    loadStylists();
  });

  document.getElementById("sort-select").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    renderStylists();
  });

  document.getElementById("view-list-btn").addEventListener("click", () => {
    state.viewMode = "list";
    document.getElementById("view-list-btn").classList.add("active");
    document.getElementById("view-grid-btn").classList.remove("active");
    renderStylists();
  });

  document.getElementById("view-grid-btn").addEventListener("click", () => {
    state.viewMode = "grid";
    document.getElementById("view-grid-btn").classList.add("active");
    document.getElementById("view-list-btn").classList.remove("active");
    renderStylists();
  });

  document.getElementById("fav-filter-btn").addEventListener("click", () => {
    state.favoritesOnly = !state.favoritesOnly;
    document.getElementById("fav-filter-btn").classList.toggle("active", state.favoritesOnly);
    document.getElementById("listings-heading").textContent = state.favoritesOnly
      ? "Избранные мастера Сайрама"
      : "Объявления мастеров Сайрама";
    renderStylists();
    document.getElementById("listings-section").scrollIntoView({ behavior: "smooth" });
  });

  document.querySelectorAll("[data-close-modal]").forEach((el) => {
    el.addEventListener("click", () => closeModal(el.dataset.closeModal));
  });

  document.getElementById("close-success-btn").addEventListener("click", () => closeModal("booking-modal"));
  document.getElementById("booking-form").addEventListener("submit", handleBookingSubmit);
  setupBookingInputs();
  document.getElementById("ask-form").addEventListener("submit", handleAskSubmit);

  document.getElementById("open-cabinet-btn").addEventListener("click", async () => {
    openModal("cabinet-modal");
    await loadStylistDashboard();
  });

  document.getElementById("stylist-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const u = document.getElementById("login-username").value.trim();
    const p = document.getElementById("login-pin").value.trim();
    await performStylistLogin(u, p);
  });

  document.getElementById("toggle-availability-btn").addEventListener("click", async () => {
    if (!state.currentStylist) return;
    try {
      const next = !state.currentStylist.is_available;
      const res = await apiFetch("/api/stylist/status", {
        method: "PATCH",
        body: JSON.stringify({ is_available: next }),
      });
      showToast(res.message);
      await loadStylistDashboard();
      await loadStylists();
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("refresh-bookings-btn").addEventListener("click", loadStylistDashboard);

  setupExpenseSuggest();
  setupRegisterForm();
  setupPinForm();

  document.getElementById("finance-periods").addEventListener("click", (e) => {
    const btn = e.target.closest(".finance-period");
    if (!btn) return;
    state.finance.period = btn.dataset.period;
    renderFinanceReport();
    loadStylistAnalytics();
  });

  document.getElementById("expense-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = document.getElementById("expense-title").value.trim();
    const category = document.getElementById("expense-category").value;
    const amount = Number(document.getElementById("expense-amount").value);
    const expenseDate = document.getElementById("expense-date").value;
    const note = document.getElementById("expense-note").value.trim();
    try {
      await apiFetch("/api/stylist/expenses", {
        method: "POST",
        body: JSON.stringify({
          title,
          category,
          amount,
          expense_date: expenseDate,
          note,
        }),
      });
      document.getElementById("expense-title").value = "";
      document.getElementById("expense-amount").value = "";
      document.getElementById("expense-note").value = "";
      await loadStylistDashboard();
      showToast("Расход добавлен");
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("logout-stylist-btn").addEventListener("click", async () => {
    await apiFetch("/api/stylist/logout", { method: "POST" }).catch(() => {});
    state.stylistToken = "";
    state.currentStylist = null;
    localStorage.removeItem("sayram_stylist_token");
    updateCabinetHeaderBtn();
    showCabinetLoginView();
    showToast("Вы вышли из кабинета");
  });
}

async function init() {
  persistFavorites();
  wireEvents();
  if (typeof initFeatures === "function") initFeatures();
  await Promise.all([loadStylists(), loadFaqs()]);
  if (state.stylistToken) {
    await loadStylistDashboard();
  }
}

init().catch((err) => {
  console.error(err);
  showToast("Ошибка подключения к серверу");
});
