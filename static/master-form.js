// Форма «Добавить мастера» — общая для кабинета салона (/salon) и «Кабинета мастера» на сайте.
//
//   MasterForm.mount(rootEl, {
//     withSalonPin: true,        // показать поле «PIN салона» (вход без токена владельца)
//     getToken: () => "...",     // токен владельца, если есть
//     onCreated: (stylist, creds) => {},
//     onCancel: () => {},
//     toast: (msg) => {},
//   })
//   → { reset(), focus(), fill(profile) }
//
// Режим редактирования (mode: "edit"):
//   MasterForm.mount(rootEl, {
//     mode: "edit",
//     who: "owner" | "stylist",    // мастер не меняет имя и рубрику, но может указать свой Telegram
//     endpoint: () => "/api/stylist/profile",
//     getToken, onSaved: (data) => {}, onCancel, toast,
//   })
(function () {
  const escHtml = (value) =>
    String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");

  let categoriesPromise = null;
  function loadCategories() {
    categoriesPromise ||= fetch("/api/categories")
      .then((r) => r.json())
      .then((d) => d.categories || [])
      .catch(() => {
        categoriesPromise = null;
        return [];
      });
    return categoriesPromise;
  }

  // Уменьшаем фото в браузере: до 900 px по большей стороне, JPEG ~85%
  function resizePhoto(file, maxSide = 900) {
    return new Promise((resolve, reject) => {
      if (!/^image\/(jpeg|png|webp)$/.test(file.type)) {
        reject(new Error("Выберите картинку JPG, PNG или WEBP"));
        return;
      }
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        resolve(canvas.toDataURL("image/jpeg", 0.85));
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error("Не удалось открыть фото"));
      };
      img.src = url;
    });
  }

  function template(opts, uid) {
    const { withSalonPin } = opts;
    const edit = opts.mode === "edit";
    const self = edit && opts.who === "stylist";
    return `
      <form class="ms-form" novalidate>
        <h3 class="ms-form-title">${edit ? (self ? "Мой профиль" : "Редактировать мастера") : "Новый мастер"}</h3>

        <div class="ms-photo-row">
          <label class="ms-photo" for="${uid}-photo" title="Выбрать фото">
            <img class="ms-photo-preview hidden" alt="" />
            <span class="ms-photo-placeholder">+ Фото</span>
          </label>
          <input id="${uid}-photo" class="ms-photo-input" type="file" accept="image/jpeg,image/png,image/webp" hidden />
          <div class="ms-photo-hint">
            ${edit ? "Нажмите на фото, чтобы заменить его." : "Фото мастера (необязательно)."} JPG, PNG или WEBP — уменьшится автоматически.
            <button type="button" class="ms-link ms-photo-clear hidden">Убрать фото</button>
          </div>
        </div>

        <div class="ms-grid">
          <div class="field ${self ? "hidden" : ""}">
            <label for="${uid}-name">Имя и фамилия *</label>
            <input id="${uid}-name" name="name" type="text" maxlength="60" placeholder="Например: Камила Ахмедова" />
          </div>
          <div class="field">
            <label for="${uid}-title">Должность *</label>
            <input id="${uid}-title" name="title" type="text" maxlength="80" placeholder="Например: Мастер маникюра" />
          </div>
          <div class="field ${self ? "hidden" : ""}">
            <label for="${uid}-category">Рубрика *</label>
            <select id="${uid}-category" name="category"></select>
          </div>
          <div class="field">
            <label for="${uid}-experience">Стаж (лет)</label>
            <input id="${uid}-experience" name="experience_years" type="number" min="0" max="60" value="1" />
          </div>
          <div class="field ms-wide">
            <label for="${uid}-location">Адрес *</label>
            <input id="${uid}-location" name="location" type="text" maxlength="120" placeholder="Например: Центр Сайрама, ул. Ибрагим Ата 18" />
          </div>
          <div class="field">
            <label for="${uid}-start">Работает с</label>
            <input id="${uid}-start" name="work_start" type="time" value="09:00" />
          </div>
          <div class="field">
            <label for="${uid}-end">до</label>
            <input id="${uid}-end" name="work_end" type="time" value="19:00" />
          </div>
          <div class="field ms-wide">
            <label for="${uid}-bio">О мастере</label>
            <textarea id="${uid}-bio" name="bio" rows="2" maxlength="400" placeholder="Коротко: в чём мастер сильнее всего"></textarea>
          </div>
          ${
            edit
              ? `<div class="field">
                   <label for="${uid}-whatsapp">WhatsApp</label>
                   <input id="${uid}-whatsapp" name="whatsapp" type="tel" maxlength="20" placeholder="+7 701 123 45 67" />
                 </div>
                 <div class="field">
                   <label for="${uid}-instagram">Instagram</label>
                   <input id="${uid}-instagram" name="instagram" type="text" maxlength="60" placeholder="@sayram.style" />
                 </div>`
              : ""
          }
          ${
            self
              ? `<div class="field ms-wide">
                   <label for="${uid}-telegram">Telegram chat id (уведомления о записях)</label>
                   <input id="${uid}-telegram" name="telegram_chat_id" type="text" maxlength="22" placeholder="Например: 123456789" />
                   <small class="ms-help ms-telegram-help"></small>
                 </div>`
              : ""
          }
        </div>

        <h4 class="ms-sub ${edit ? "hidden" : ""}">Вход в кабинет мастера</h4>
        <div class="ms-grid ${edit ? "hidden" : ""}">
          <div class="field">
            <label for="${uid}-username">Логин *</label>
            <input id="${uid}-username" name="username" type="text" maxlength="20" autocomplete="off" placeholder="kamila" />
          </div>
          <div class="field">
            <label for="${uid}-pin">PIN мастера (4 цифры) *</label>
            <input id="${uid}-pin" name="pin" type="text" inputmode="numeric" maxlength="4" autocomplete="off" placeholder="4 цифры, не 1111 и не 1234" />
          </div>
        </div>

        <h4 class="ms-sub">Услуги и цены *</h4>
        ${edit ? `<p class="ms-help">Убранная услуга скрывается с сайта; уже записанные на неё клиенты остаются.</p>` : ""}
        <div class="ms-services"></div>
        <button type="button" class="ms-link ms-add-service">+ Ещё услуга</button>

        ${
          withSalonPin
            ? `<div class="ms-salon-pin">
                 <div class="field">
                   <label for="${uid}-salon-pin">PIN салона *</label>
                   <input id="${uid}-salon-pin" name="salon_pin" type="password" inputmode="numeric" maxlength="20" autocomplete="off" placeholder="••••" />
                 </div>
                 <small>Добавить мастера может только салон — спросите PIN у владельца.</small>
               </div>`
            : ""
        }

        <div class="alert-error ms-error hidden"></div>

        <div class="ms-actions">
          <button type="button" class="btn-olx-outline-sm ms-cancel">Отмена</button>
          <button type="submit" class="btn-olx-primary ms-submit">${edit ? "Сохранить изменения" : "Сохранить мастера"}</button>
        </div>
      </form>`;
  }

  let counter = 0;

  function mount(root, options = {}) {
    const opts = {
      withSalonPin: false,
      mode: "create",
      who: "owner",
      endpoint: () => "/api/owner/stylists",
      getToken: () => "",
      onCreated: () => {},
      onSaved: () => {},
      onCancel: () => {},
      toast: () => {},
      ...options,
    };
    const edit = opts.mode === "edit";
    const submitLabel = edit ? "Сохранить изменения" : "Сохранить мастера";
    const uid = `msf${++counter}`;
    root.innerHTML = template(opts, uid);

    const form = root.querySelector(".ms-form");
    const $ = (sel) => form.querySelector(sel);
    const field = (name) => form.elements.namedItem(name);
    const services = $(".ms-services");
    const errEl = $(".ms-error");
    const submit = $(".ms-submit");
    let photo = "";
    let photoChanged = false;

    loadCategories().then((cats) => {
      field("category").innerHTML = cats.map((c) => `<option value="${escHtml(c.value)}">${escHtml(c.label)}</option>`).join("");
    });

    function addServiceRow(svc = null) {
      if (services.children.length >= 12) {
        opts.toast("Не больше 12 услуг");
        return;
      }
      const row = document.createElement("div");
      row.className = "ms-service-row";
      if (svc && svc.id) row.dataset.id = String(svc.id);
      row.innerHTML = `
        <input type="text" class="ms-svc-name" maxlength="80" placeholder="Название услуги" aria-label="Название услуги" />
        <label class="ms-num"><input type="number" class="ms-svc-price" min="100" step="500" placeholder="5000" aria-label="Цена" /><span>₸</span></label>
        <label class="ms-num"><input type="number" class="ms-svc-duration" min="10" max="600" step="5" value="60" aria-label="Длительность" /><span>мин</span></label>
        <button type="button" class="ms-remove" title="Удалить услугу" aria-label="Удалить услугу">✕</button>`;
      if (svc) {
        row.querySelector(".ms-svc-name").value = svc.name;
        row.querySelector(".ms-svc-price").value = svc.price;
        row.querySelector(".ms-svc-duration").value = svc.duration_min;
      }
      row.querySelector(".ms-remove").addEventListener("click", () => {
        if (services.children.length > 1) row.remove();
        else opts.toast("Нужна хотя бы одна услуга");
      });
      services.appendChild(row);
    }

    function setPhoto(dataUrl, changed = true) {
      photo = dataUrl;
      photoChanged = changed;
      const preview = $(".ms-photo-preview");
      preview.src = dataUrl || "";
      preview.classList.toggle("hidden", !dataUrl);
      $(".ms-photo-placeholder").classList.toggle("hidden", Boolean(dataUrl));
      $(".ms-photo-clear").classList.toggle("hidden", !dataUrl || edit);
    }

    // заполнить форму данными мастера (режим редактирования)
    function fill(profile, photoUrl = "") {
      reset();
      ["name", "title", "location", "bio", "work_start", "work_end", "whatsapp", "instagram", "telegram_chat_id"].forEach((key) => {
        const el = field(key);
        if (el && profile[key] != null) el.value = profile[key];
      });
      if (field("experience_years")) field("experience_years").value = profile.experience_years ?? 0;
      loadCategories().then(() => {
        if (profile.category) field("category").value = profile.category;
      });
      if (profile.category) field("category").value = profile.category;
      services.innerHTML = "";
      (profile.services || []).forEach((svc) => addServiceRow(svc));
      if (!services.children.length) addServiceRow();
      setPhoto(photoUrl, false);
      const tgHelp = $(".ms-telegram-help");
      if (tgHelp) {
        tgHelp.textContent = profile.telegram_enabled
          ? "Напишите боту салона /start и узнайте свой id у @userinfobot."
          : "Уведомления включатся, когда салон подключит Telegram-бота.";
      }
    }

    function reset() {
      form.reset();
      services.innerHTML = "";
      addServiceRow();
      setPhoto("", false);
      errEl.classList.add("hidden");
    }

    $(".ms-add-service").addEventListener("click", () => addServiceRow());
    $(".ms-cancel").addEventListener("click", () => opts.onCancel());
    $(".ms-photo-clear").addEventListener("click", () => setPhoto(""));
    $(".ms-photo-input").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      e.target.value = "";
      if (!file) return;
      try {
        setPhoto(await resizePhoto(file));
      } catch (err) {
        opts.toast(err.message);
      }
    });

    // логин — только латиница/цифры/_, PIN — только цифры
    field("username").addEventListener("input", (e) => {
      e.target.value = e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "");
    });
    field("pin").addEventListener("input", (e) => {
      e.target.value = e.target.value.replace(/\D/g, "").slice(0, 4);
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      errEl.classList.add("hidden");

      const serviceRows = [...services.querySelectorAll(".ms-service-row")]
        .map((row) => ({
          id: row.dataset.id ? Number(row.dataset.id) : null,
          name: row.querySelector(".ms-svc-name").value.trim(),
          price: Number(row.querySelector(".ms-svc-price").value),
          duration_min: Number(row.querySelector(".ms-svc-duration").value),
        }))
        .filter((s) => s.name || s.price);
      if (edit) {
        await saveEdit(serviceRows);
        return;
      }

      const payload = {
        name: field("name").value,
        title: field("title").value,
        category: field("category").value,
        experience_years: Number(field("experience_years").value || 0),
        location: field("location").value,
        work_start: field("work_start").value,
        work_end: field("work_end").value,
        bio: field("bio").value,
        username: field("username").value,
        pin: field("pin").value,
        services: serviceRows.map(({ id, ...rest }) => rest),
        photo: photo || null,
      };
      if (opts.withSalonPin) payload.salon_pin = field("salon_pin").value.trim();

      const headers = { "Content-Type": "application/json" };
      const token = opts.getToken();
      if (token) headers.Authorization = `Bearer ${token}`;

      submit.disabled = true;
      submit.textContent = "Сохраняем…";
      try {
        const resp = await fetch("/api/owner/stylists", { method: "POST", headers, body: JSON.stringify(payload) });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.error || "Не удалось сохранить мастера");
        await opts.onCreated(data.stylist, { username: payload.username, pin: payload.pin, message: data.message });
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
        errEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } finally {
        submit.disabled = false;
        submit.textContent = submitLabel;
      }
    });

    async function saveEdit(serviceRows) {
      const payload = {
        title: field("title").value,
        location: field("location").value,
        bio: field("bio").value,
        experience_years: Number(field("experience_years").value || 0),
        work_start: field("work_start").value,
        work_end: field("work_end").value,
        whatsapp: field("whatsapp").value,
        instagram: field("instagram").value,
        services: serviceRows,
      };
      if (opts.who === "owner") {
        payload.name = field("name").value;
        payload.category = field("category").value;
      } else {
        payload.telegram_chat_id = field("telegram_chat_id").value.trim();
      }
      if (photoChanged && photo) payload.photo = photo;

      const headers = { "Content-Type": "application/json" };
      const token = opts.getToken();
      if (token) headers.Authorization = `Bearer ${token}`;
      submit.disabled = true;
      submit.textContent = "Сохраняем…";
      try {
        const resp = await fetch(opts.endpoint(), { method: "PATCH", headers, body: JSON.stringify(payload) });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.error || "Не удалось сохранить");
        photoChanged = false;
        await opts.onSaved(data);
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
        errEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } finally {
        submit.disabled = false;
        submit.textContent = submitLabel;
      }
    }

    reset();
    return { reset, fill, focus: () => field(edit && opts.who === "stylist" ? "title" : "name").focus() };
  }

  window.MasterForm = { mount, resizePhoto };
})();
