/* Radar de descuentos — UI layer. All data/filter logic lives in engine.js (window.RadarEngine). */
(() => {
  "use strict";

  const E = window.RadarEngine;
  const DATA_URL = "data/promos.json";
  const PAGE = 40;
  const PREFS_KEY = "radar-prefs-v2";
  const THEME_KEY = "radar-theme";
  const OWNED_FALLBACK = ["MODO", "Galicia", "Mercado Pago"];
  const ADDR_LIMIT = 6;

  const $ = (id) => document.getElementById(id);
  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const fmtMoney = (n) =>
    "$" + Math.round(Number(n)).toLocaleString("es-AR", { maximumFractionDigits: 0 });
  const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

  const ICON_PIN =
    '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 14.5s4.8-4.2 4.8-8A4.8 4.8 0 0 0 3.2 6.5c0 3.8 4.8 8 4.8 8Z"/><circle cx="8" cy="6.4" r="1.6"/></svg>';
  const ICON_OUT =
    '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3.5h6.5V10M12.2 3.8 5.5 10.5"/></svg>';

  const state = {
    base: [],
    zonePromos: new Map(),
    carrefourFiles: {},
    sourcesMeta: {},
    locationMeta: {},
    generatedAt: null,
    ownedMethods: new Set(OWNED_FALLBACK),
    profileCards: ["debit_visa"],
    placesIndex: null,
    provinceCache: new Map(),
    detailsCache: new Map(),
    cityContext: null,
    zone: { zoneId: "corrientes", label: "Corrientes", isFallback: false },
    province: "CORRIENTES",
    city: "CORRIENTES",
    scope: "city",
    query: "",
    onlyToday: true,
    payableOnly: true,
    onlyNew: false,
    eminent: false,
    category: "all",
    kinds: new Set(),
    sources: new Set(),
    gcards: new Set(["debit_visa"]),
    minDiscount: 0,
    sortBy: "discount_desc",
    today: new Date().getDay(),
    results: [],
    rendered: 0,
    modalProvince: "CORRIENTES",
  };

  /* ---------------- Persistence ---------------- */

  function loadPrefs() {
    try {
      return JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") || {};
    } catch (_) {
      return {};
    }
  }

  function savePrefs() {
    try {
      localStorage.setItem(
        PREFS_KEY,
        JSON.stringify({
          province: state.province,
          city: state.city,
          scope: state.scope,
          gcards: [...state.gcards],
          eminent: state.eminent,
          payableOnly: state.payableOnly,
        })
      );
    } catch (_) {
      /* storage unavailable */
    }
  }

  function readUrl() {
    const out = {};
    try {
      const p = new URLSearchParams(location.search);
      for (const [k, v] of p) out[k] = v;
    } catch (_) {
      /* ignore */
    }
    return out;
  }

  function applyInitialState() {
    const url = readUrl();
    const prefs = loadPrefs();
    const list = (v) => (v ? v.split(",").map((s) => s.trim()).filter(Boolean) : []);

    state.province = (url.prov || prefs.province || state.locationMeta.default_province || "CORRIENTES").toUpperCase();
    state.city = (url.ciudad || prefs.city || state.locationMeta.default_city || "CORRIENTES").toUpperCase();
    if (url.prov) state.province = url.prov.replace(/-/g, " ").toUpperCase();
    if (url.ciudad) state.city = url.ciudad.replace(/-/g, " ").toUpperCase();
    state.scope = url.scope === "online" || (!url.scope && prefs.scope === "online") ? "online" : "city";
    state.query = url.q || "";
    state.onlyToday = url.hoy !== "0";
    state.onlyNew = url.new === "1";
    state.eminent = url.eminent === "1" || (url.eminent === undefined && prefs.eminent === true);
    state.payableOnly = url.pagar ? url.pagar !== "0" : prefs.payableOnly !== false;
    if (url.cat && E.QUICK_CATEGORIES.some((c) => c.id === url.cat)) state.category = url.cat;
    const validKinds = new Set(E.PROMO_KINDS.map((k) => k.id));
    state.kinds = new Set(list(url.tipo).filter((k) => validKinds.has(k)));
    state.sources = new Set(list(url.src).filter((s) => E.SOURCE_LABELS[s]));
    const min = Number(url.min);
    if (min > 0 && min <= 60) state.minDiscount = Math.round(min / 5) * 5;
    if (["discount_desc", "expiring_soon", "newest"].includes(url.sort)) state.sortBy = url.sort;

    const validCards = new Set(E.GALICIA_CARD_OPTIONS.map((c) => c.id));
    if (url.gcard !== undefined) {
      state.gcards = new Set(url.gcard === "all" ? [] : list(url.gcard).filter((c) => validCards.has(c)));
    } else if (Array.isArray(prefs.gcards)) {
      state.gcards = new Set(prefs.gcards.filter((c) => validCards.has(c)));
    } else {
      state.gcards = new Set(state.profileCards.filter((c) => validCards.has(c)));
    }
  }

  function syncUrl() {
    try {
      const p = new URLSearchParams();
      const defProv = state.locationMeta.default_province || "CORRIENTES";
      const defCity = state.locationMeta.default_city || "CORRIENTES";
      if (state.province !== defProv || state.city !== defCity) {
        p.set("prov", E.slugify(state.province));
        p.set("ciudad", E.slugify(state.city));
      }
      if (state.scope !== "city") p.set("scope", state.scope);
      if (state.query.trim()) p.set("q", state.query.trim());
      if (!state.onlyToday) p.set("hoy", "0");
      if (!state.payableOnly) p.set("pagar", "0");
      if (state.onlyNew) p.set("new", "1");
      if (state.eminent) p.set("eminent", "1");
      if (state.category !== "all") p.set("cat", state.category);
      if (state.kinds.size) p.set("tipo", [...state.kinds].join(","));
      if (state.sources.size) p.set("src", [...state.sources].join(","));
      if (state.minDiscount) p.set("min", String(state.minDiscount));
      if (state.sortBy !== "discount_desc") p.set("sort", state.sortBy);
      const defCards = new Set(state.profileCards);
      const sameCards = defCards.size === state.gcards.size && [...defCards].every((c) => state.gcards.has(c));
      if (!sameCards) p.set("gcard", state.gcards.size ? [...state.gcards].join(",") : "all");
      const qs = p.toString();
      history.replaceState(null, "", qs ? `${location.pathname}?${qs}` : location.pathname);
    } catch (_) {
      /* ignore */
    }
  }

  /* ---------------- Data loading ---------------- */

  async function getJson(path) {
    const resp = await fetch(path, { cache: "no-cache" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return resp.json();
  }

  async function loadZone(zoneId) {
    if (!zoneId || state.zonePromos.has(zoneId)) return;
    const path = state.carrefourFiles[zoneId];
    if (!path) return;
    try {
      const data = await getJson(path);
      const promos = Array.isArray(data) ? data : data.promos || [];
      state.zonePromos.set(zoneId, promos.map(E.preparePromo));
    } catch (_) {
      state.zonePromos.set(zoneId, []);
    }
  }

  async function cached(map, key, path) {
    if (map.has(key)) return map.get(key);
    let data = null;
    try {
      data = await getJson(path);
    } catch (_) {
      data = null;
    }
    map.set(key, data);
    return data;
  }

  async function activateLocation(rawProv, rawCity, { persist = true } = {}) {
    let prov = String(rawProv || "CORRIENTES").toUpperCase();
    let city = String(rawCity || "CORRIENTES").toUpperCase();
    let provData = null;
    let details = null;

    if (state.placesIndex) {
      const provEntry =
        E.findProvinceInIndex(state.placesIndex, prov) ||
        E.findProvinceInIndex(state.placesIndex, state.locationMeta.default_province || "CORRIENTES");
      if (provEntry) {
        prov = provEntry.name;
        const cityEntry =
          E.findCityInProvince(provEntry, city) ||
          provEntry.cities.slice().sort((a, b) => (b.store_count || 0) - (a.store_count || 0))[0];
        if (cityEntry) {
          city = cityEntry.name;
          [provData, details] = await Promise.all([
            cached(state.provinceCache, provEntry.slug, `data/places/${provEntry.slug}.json`),
            cityEntry.detail_slug
              ? cached(state.detailsCache, cityEntry.detail_slug, `data/places/details/${cityEntry.detail_slug}.json`)
              : Promise.resolve(null),
          ]);
        }
      }
    }

    state.province = prov;
    state.city = city;
    state.modalProvince = prov;
    state.cityContext = E.buildCityContext(prov, city, provData, details);
    state.zone = E.deriveCarrefourZone(
      prov,
      state.locationMeta.province_to_carrefour_zone || {},
      state.sourcesMeta.carrefour
    );
    await loadZone(state.zone.zoneId);
    if (persist) savePrefs();
    update();
  }

  async function load() {
    show("loading", true);
    show("error", false);
    try {
      const payload = await getJson(`${DATA_URL}?t=${Date.now()}`);
      state.generatedAt = payload.generated_at || null;
      state.sourcesMeta = payload.sources || {};
      state.locationMeta = payload.location || {};
      state.carrefourFiles = payload.carrefour_files || {};
      const owned = payload.profile && payload.profile.payment_methods;
      if (Array.isArray(owned) && owned.length) state.ownedMethods = new Set(owned);
      if (payload.profile && Array.isArray(payload.profile.galicia_cards)) {
        state.profileCards = payload.profile.galicia_cards;
      }
      state.base = (payload.promos || []).map(E.preparePromo);
      applyInitialState();
      $("q").value = state.query;
      try {
        state.placesIndex = await getJson(state.locationMeta.places_index || "data/places/index.json");
      } catch (_) {
        state.placesIndex = null;
      }
      renderStatic();
      await activateLocation(state.province, state.city, { persist: false });
    } catch (err) {
      show("loading", false);
      show("error", true);
      $("error-msg").textContent = `Revisá tu conexión e intentá de nuevo (${err.message}).`;
      $("updated").textContent = "Sin datos";
    }
  }

  /* ---------------- Filtering ---------------- */

  function allPromos() {
    return state.base.concat(state.zonePromos.get(state.zone.zoneId) || []);
  }

  function filters(overrides = {}) {
    return {
      scope: state.scope,
      onlyToday: state.onlyToday,
      todayDay: state.today,
      selectedGaliciaCards: state.gcards,
      category: state.category,
      selectedSources: state.sources,
      selectedPayments: new Set(),
      minDiscount: state.minDiscount,
      onlyNew: state.onlyNew,
      query: state.query,
      eminent: state.eminent,
      payableOnly: state.payableOnly,
      ownedMethods: state.ownedMethods,
      kinds: state.kinds,
      ...overrides,
    };
  }

  function compute() {
    const all = allPromos();
    const f = filters();
    const ctx = state.cityContext;
    const zone = state.zone;

    const scopeCounts = { city: 0, online: 0 };
    const catCounts = new Map();
    const kindCounts = new Map();
    const results = [];

    for (const p of all) {
      // Counts for the scope switch ignore the current scope.
      const baseOk = E.matchesFilters(p, f, ctx, zone, { ignoreScope: true });
      if (baseOk) {
        if (E.matchesScope(p, "city", ctx, zone)) scopeCounts.city += 1;
        if (E.matchesScope(p, "online", ctx, zone)) scopeCounts.online += 1;
      }
      if (E.matchesFilters(p, f, ctx, zone, { ignoreCategory: true })) {
        catCounts.set(p._quickCategory, (catCounts.get(p._quickCategory) || 0) + 1);
        catCounts.set("all", (catCounts.get("all") || 0) + 1);
      }
      if (E.matchesFilters(p, f, ctx, zone, { ignoreKind: true })) {
        const k = E.promoKind(p);
        kindCounts.set(k, (kindCounts.get(k) || 0) + 1);
      }
      if (E.matchesFilters(p, f, ctx, zone)) results.push(p);
    }

    return { results: E.sortPromos(results, state.sortBy), scopeCounts, catCounts, kindCounts };
  }

  /* ---------------- Rendering helpers ---------------- */

  function show(id, on) {
    $(id).hidden = !on;
  }

  function cityLabel() {
    return E.formatPlaceTitle(state.city);
  }

  function tagHTML(p) {
    const deal = p.deal;
    const eff = E.effectivePct(p);
    let big;
    let sub;
    if (deal && p.promo_type === "multibuy") {
      big = esc(deal.label);
      sub = eff ? `≈${eff}% c/u` : "promo";
    } else if (deal && p.promo_type === "second_unit") {
      big = `${esc(deal.second_unit_pct ?? "")}<small>%</small>`;
      sub = "en la 2da";
    } else if (p.discount_pct) {
      big = `${p.discount_pct}<small>%</small>`;
      const b = E.normalize(p.benefit);
      sub = b.includes("reintegro") ? "reintegro" : p.source === "carrefour" && p.price ? "menos" : "ahorro";
      if (p.installments) sub += ` + ${p.installments} cuotas`;
    } else if (p.installments) {
      big = String(p.installments);
      sub = "cuotas sin interés";
    } else {
      big = "%";
      sub = "promo";
    }
    return `<span class="tag"><span class="tag__big">${big}</span><span class="tag__sub">${esc(sub)}</span></span>`;
  }

  function promoName(p) {
    return p.source === "carrefour" && p.promo_type !== "payment_method" ? p.title : p.merchant || p.title;
  }

  function flagsHTML(p, loc) {
    const out = [];
    const exp = E.getExpiryMeta(p.valid_until || (p.deal && p.deal.ends));
    if (exp && exp.urgent) out.push(["hot", exp.text]);
    if (p.days && E.normalize(p.days) !== "todos los dias") out.push(["", p.days]);
    for (const b of E.getGaliciaCardBadges(p)) {
      out.push([b.kind === "debit" ? "ok" : b.kind === "premium" ? "info" : "", b.label]);
    }
    if (p.deal) {
      if (p.deal.online_only) out.push(["", "Solo online"]);
      if (p.deal.requires_loyalty) out.push(["info", "Mi Carrefour"]);
      if (p.deal.max_units) out.push(["", `Máx. ${p.deal.max_units} un.`]);
    }
    if ((p.payment_methods || []).includes("tarjeta_carrefour")) out.push(["info", "Tarjeta Carrefour"]);
    if (loc && loc.kind === "galicia-city" && loc.storeCount) {
      out.push(["", `${loc.storeCount} ${loc.storeCount === 1 ? "local" : "locales"}`]);
    }
    if (loc && loc.kind === "modo-inferred") out.push(["", "Sucursal estimada"]);
    if (p.is_new) out.push(["ok", "Nuevo"]);
    out.push(["src", E.SOURCE_LABELS[p.source] || p.source]);
    return `<div class="flags">${out
      .map(([k, t]) => `<span class="flag${k ? ` flag--${k}` : ""}">${esc(t)}</span>`)
      .join("")}</div>`;
  }

  function detailHTML(p, loc) {
    const parts = [];
    if (p.source === "carrefour" && p.promo_type !== "price_drop") parts.push(`<p>${esc(p.benefit)}</p>`);
    if (loc && loc.kind === "carrefour") {
      parts.push(`<p>Precio de <strong>${esc(loc.label)}</strong>${loc.isFallbackZone ? ` (no hay datos de Carrefour para tu provincia)` : ""}.</p>`);
    }
    if (loc && loc.kind === "galicia-city" && loc.addresses && loc.addresses.length) {
      const seen = new Set();
      const addrs = loc.addresses.filter((a) => {
        const k = E.normalize(a.address);
        if (seen.has(k)) return false;
        seen.add(k);
        return true;
      });
      const items = addrs
        .slice(0, ADDR_LIMIT)
        .map((a) => {
          const clean = E.cleanStreetAddress(E.formatPlaceTitle(a.address));
          const url = E.buildGoogleMapsUrl(a.brand, a.address, loc.cityLabel, loc.provinceLabel);
          return `<li><a href="${esc(url)}" target="_blank" rel="noopener">${ICON_PIN}<span>${esc(clean)}</span></a></li>`;
        })
        .join("");
      const rest = addrs.length > ADDR_LIMIT ? `<p class="hint">y ${addrs.length - ADDR_LIMIT} locales más</p>` : "";
      parts.push(`<ul class="addr">${items}</ul>${rest}`);
    } else if (loc && loc.kind === "modo-inferred") {
      parts.push(`<p>MODO no publica los locales adheridos. La cadena tiene sucursal en ${esc(cityLabel())}, pero confirmalo antes de pagar.</p>`);
    }
    const methods = (p.payment_methods || []).filter((m) => m !== "tarjeta_carrefour");
    if (methods.length && p.source !== "carrefour") parts.push(`<p class="hint">Medios: ${esc(methods.join(", "))}</p>`);
    if (p.url) {
      parts.push(`<a class="go" href="${esc(p.url)}" target="_blank" rel="noopener">Ver en ${esc(E.SOURCE_LABELS[p.source] || "la fuente")} ${ICON_OUT}</a>`);
    }
    return parts.join("");
  }

  function promoHTML(p) {
    const loc = E.getPromoLocationInfo(p, state.scope, state.cityContext, state.zone);
    const name = promoName(p);
    const img = p.image ? `<img class="promo__img" src="${esc(p.image)}" alt="" loading="lazy" width="52" height="52">` : "";
    let line;
    if (p.source === "carrefour" && p.price && p.list_price && p.promo_type !== "payment_method") {
      const was = Number(p.list_price) > Number(p.price) ? `<span class="price__was">${fmtMoney(p.list_price)}</span>` : "";
      line = `<div class="price"><span class="price__now">${fmtMoney(p.price)}</span>${was}</div>`;
    } else {
      line = `<p class="promo__benefit">${esc(p.benefit)}</p>`;
    }
    return `<li class="promo"><details><summary>${tagHTML(p)}<div class="promo__main"><div class="promo__top"><span class="promo__name">${esc(name)}</span>${img}</div>${line}${flagsHTML(p, loc)}</div></summary><div class="promo__more">${detailHTML(p, loc)}</div></details></li>`;
  }

  function pickHTML(p) {
    const name = promoName(p);
    const meta =
      p.source === "carrefour" && p.price
        ? `${fmtMoney(p.price)} · ${E.SOURCE_LABELS.carrefour}`
        : `${p.benefit} · ${E.SOURCE_LABELS[p.source] || ""}`;
    return `<li class="pick"><a href="#promo-${esc(p.id)}" data-id="${esc(p.id)}">${tagHTML(p)}<span class="pick__body"><span class="pick__name">${esc(name)}</span><span class="pick__meta">${esc(meta)}</span></span></a></li>`;
  }

  /* ---------------- Renderers ---------------- */

  function renderStatic() {
    $("f-today-day").textContent = E.WEEKDAYS_ES[state.today];
    $("f-payable-hint").textContent = [...state.ownedMethods].filter((m) => m !== "tarjeta_carrefour").join(", ");

    $("f-gcards").innerHTML = E.GALICIA_CARD_OPTIONS.map(
      (c) => `<button type="button" class="chip" data-gcard="${c.id}">${esc(c.label)}</button>`
    ).join("");
    $("f-sources").innerHTML = Object.entries(E.SOURCE_LABELS)
      .map(([id, label]) => `<button type="button" class="chip" data-src="${id}">${esc(label)}</button>`)
      .join("");

    const health = Object.entries(state.sourcesMeta).map(([id, meta]) => {
      const ok = meta && meta.status === "ok";
      const count = id === "carrefour" && meta.zones && meta.zones[state.zone.zoneId] ? meta.zones[state.zone.zoneId].count : meta.count;
      return `<li><i class="${ok ? "" : "bad"}"></i>${esc(E.SOURCE_LABELS[id] || id)}<span>${ok ? `${count ?? 0} promos` : "con error"}</span></li>`;
    });
    $("health").innerHTML = health.join("");

    $("p-quick").innerHTML = E.QUICK_CITIES.map(
      (c) => `<button type="button" class="chip" data-prov="${esc(c.province)}" data-city="${esc(c.city)}">${esc(c.label)}</button>`
    ).join("");
  }

  function renderHeader(view) {
    const city = cityLabel();
    const day = cap(E.WEEKDAYS_ES[state.today]);
    $("place-label").textContent = city;
    $("intro-kicker").textContent = state.onlyToday ? `${day} · ${state.scope === "online" ? "online" : city}` : state.scope === "online" ? "Online" : city;
    const n = view.results.length.toLocaleString("es-AR");
    const when = state.onlyToday ? "para usar hoy" : "vigentes";
    $("intro-title").innerHTML = `<mark>${n}</mark> descuentos ${when}`;
    $("updated").textContent = E.formatRelativeTime(state.generatedAt);
    $("updated").title = E.formatExactTimestamp(state.generatedAt);

    $("scope-city-label").textContent = `En ${city}`;
    $("scope-city-n").textContent = view.scopeCounts.city.toLocaleString("es-AR");
    $("scope-online-n").textContent = view.scopeCounts.online.toLocaleString("es-AR");
    $("scope-city").setAttribute("aria-pressed", String(state.scope === "city"));
    $("scope-online").setAttribute("aria-pressed", String(state.scope === "online"));

    const note = $("zone-note");
    const showZone = state.scope === "city" && state.zone.isFallback;
    note.hidden = !showZone;
    if (showZone) note.textContent = `Precios de Carrefour de ${state.zone.label}: no tenemos sucursal cargada para tu provincia.`;
  }

  function renderRails(view) {
    const todayChip = `<button type="button" class="chip chip--tag" data-today aria-pressed="${state.onlyToday}">Hoy, ${esc(E.WEEKDAYS_ES[state.today])}</button>`;
    const kinds = E.PROMO_KINDS.map((k) => {
      const n = view.kindCounts.get(k.id) || 0;
      return `<button type="button" class="chip chip--tag" data-kind="${k.id}" aria-pressed="${state.kinds.has(k.id)}">${esc(k.label)} <span class="n">${n}</span></button>`;
    }).join("");
    $("kind-rail").innerHTML = todayChip + kinds;

    $("cat-rail").innerHTML = E.QUICK_CATEGORIES.map((c) => {
      const n = view.catCounts.get(c.id) || 0;
      if (c.id !== "all" && n === 0 && state.category !== c.id) return "";
      return `<button type="button" class="chip" data-cat="${c.id}" aria-pressed="${state.category === c.id}">${c.icon}${esc(c.label)} <span class="n">${n}</span></button>`;
    }).join("");
  }

  function activeFilterList() {
    const out = [];
    if (!state.payableOnly) out.push(["payable", "Todos los medios de pago"]);
    if (state.onlyNew) out.push(["new", "Solo nuevos"]);
    if (state.eminent) out.push(["eminent", "Cliente Eminent"]);
    if (state.minDiscount) out.push(["min", `Desde ${state.minDiscount}%`]);
    for (const s of state.sources) out.push([`src:${s}`, E.SOURCE_LABELS[s]]);
    const defCards = new Set(state.profileCards);
    const sameCards = defCards.size === state.gcards.size && [...defCards].every((c) => state.gcards.has(c));
    if (!sameCards) {
      const labels = E.GALICIA_CARD_OPTIONS.filter((c) => state.gcards.has(c.id)).map((c) => c.label);
      out.push(["gcards", labels.length ? `Galicia: ${labels.join(", ")}` : "Galicia: cualquier tarjeta"]);
    }
    return out;
  }

  function renderSheetState() {
    $("f-today").checked = state.onlyToday;
    $("f-payable").checked = state.payableOnly;
    $("f-new").checked = state.onlyNew;
    $("f-eminent").checked = state.eminent;
    $("f-min").value = String(state.minDiscount);
    $("f-min-out").textContent = state.minDiscount ? `${state.minDiscount}% o más` : "Cualquiera";
    for (const b of $("f-gcards").querySelectorAll("[data-gcard]")) {
      b.setAttribute("aria-pressed", String(state.gcards.has(b.dataset.gcard)));
    }
    for (const b of $("f-sources").querySelectorAll("[data-src]")) {
      b.setAttribute("aria-pressed", String(state.sources.has(b.dataset.src)));
    }
  }

  function renderList(view) {
    state.results = view.results;
    state.rendered = 0;
    $("promos").innerHTML = "";
    show("loading", false);

    const n = view.results.length;
    $("count").textContent = n
      ? `${n.toLocaleString("es-AR")} ${n === 1 ? "descuento" : "descuentos"}${state.query ? ` para “${state.query}”` : ""}`
      : "";
    show("empty", n === 0);

    const active = activeFilterList();
    $("active").innerHTML = active
      .map(([k, t]) => `<button type="button" class="chip" data-clear="${esc(k)}" aria-label="Quitar filtro ${esc(t)}">${esc(t)} <span aria-hidden="true">×</span></button>`)
      .join("");
    const badge = $("filters-count");
    badge.hidden = active.length === 0;
    badge.textContent = String(active.length);

    const picks = !state.query && state.sortBy === "discount_desc" && n > 8 ? E.computeHighlights(view.results, 4) : [];
    show("picks", picks.length > 0);
    $("picks-grid").innerHTML = picks.map(pickHTML).join("");

    appendBatch();
  }

  function appendBatch() {
    const next = state.results.slice(state.rendered, state.rendered + PAGE);
    if (next.length) {
      $("promos").insertAdjacentHTML(
        "beforeend",
        next.map((p) => promoHTML(p).replace('<li class="promo">', `<li class="promo" id="promo-${esc(p.id)}">`)).join("")
      );
      state.rendered += next.length;
    }
    show("more", state.rendered < state.results.length);
  }

  function update() {
    const view = compute();
    renderHeader(view);
    renderRails(view);
    renderSheetState();
    renderList(view);
    syncUrl();
  }

  /* ---------------- Location dialog ---------------- */

  function renderPlaceDialog() {
    const sel = $("p-prov");
    const provinces = state.placesIndex ? state.placesIndex.provinces : [];
    sel.innerHTML = provinces
      .slice()
      .sort((a, b) => a.name.localeCompare(b.name, "es"))
      .map((p) => `<option value="${esc(p.name)}"${p.name === state.modalProvince ? " selected" : ""}>${esc(E.formatPlaceTitle(p.name))}</option>`)
      .join("");
    for (const b of $("p-quick").querySelectorAll("[data-city]")) {
      b.setAttribute("aria-pressed", String(b.dataset.city === state.city && b.dataset.prov === state.province));
    }
    renderCityList();
  }

  function renderCityList() {
    const entry = state.placesIndex && E.findProvinceInIndex(state.placesIndex, state.modalProvince);
    const q = E.normalize($("p-city").value).trim();
    const cities = entry
      ? entry.cities
          .filter((c) => !q || E.normalize(c.name).includes(q))
          .sort((a, b) => (b.store_count || 0) - (a.store_count || 0))
          .slice(0, 40)
      : [];
    $("p-cities").innerHTML = cities
      .map((c) => {
        const current = c.name === state.city && entry.name === state.province;
        return `<li><button type="button" data-prov="${esc(entry.name)}" data-city="${esc(c.name)}"${current ? ' aria-current="true"' : ""}>${esc(E.formatPlaceTitle(c.name))}<small>${c.store_count} locales${c.detail_slug ? " · con direcciones" : ""}</small></button></li>`;
      })
      .join("");
    const zone = E.deriveCarrefourZone(state.modalProvince, state.locationMeta.province_to_carrefour_zone || {}, state.sourcesMeta.carrefour);
    $("p-hint").textContent = zone.isFallback
      ? `Carrefour no tiene sucursal cargada en ${E.formatPlaceTitle(state.modalProvince)}; vas a ver precios de ${zone.label}.`
      : `Precios de Carrefour: ${zone.label}.`;
  }

  /* ---------------- Events ---------------- */

  function openDialog(d) {
    if (typeof d.showModal === "function") d.showModal();
    else d.setAttribute("open", "");
  }

  function wire() {
    let t;
    $("q").addEventListener("input", (e) => {
      clearTimeout(t);
      t = setTimeout(() => {
        state.query = e.target.value;
        update();
      }, 150);
    });

    $("scope-city").addEventListener("click", () => {
      state.scope = "city";
      savePrefs();
      update();
    });
    $("scope-online").addEventListener("click", () => {
      state.scope = "online";
      savePrefs();
      update();
    });

    $("kind-rail").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-today")) state.onlyToday = !state.onlyToday;
      else if (b.dataset.kind) {
        const k = b.dataset.kind;
        state.kinds.has(k) ? state.kinds.delete(k) : state.kinds.add(k);
      }
      update();
    });

    $("cat-rail").addEventListener("click", (e) => {
      const b = e.target.closest("[data-cat]");
      if (!b) return;
      state.category = state.category === b.dataset.cat ? "all" : b.dataset.cat;
      update();
    });

    $("sort").addEventListener("change", (e) => {
      state.sortBy = e.target.value;
      update();
    });

    $("more-btn").addEventListener("click", appendBatch);
    if ("IntersectionObserver" in window) {
      new IntersectionObserver((entries) => {
        if (entries.some((x) => x.isIntersecting) && state.rendered < state.results.length) appendBatch();
      }, { rootMargin: "600px" }).observe($("sentinel"));

      const bar = document.querySelector(".bar");
      new IntersectionObserver(([x]) => bar.classList.toggle("is-stuck", !x.isIntersecting)).observe(
        document.querySelector(".intro")
      );
    }

    $("picks-grid").addEventListener("click", (e) => {
      const a = e.target.closest("a[data-id]");
      if (!a) return;
      e.preventDefault();
      let el = document.getElementById(`promo-${a.dataset.id}`);
      while (!el && state.rendered < state.results.length) {
        appendBatch();
        el = document.getElementById(`promo-${a.dataset.id}`);
      }
      if (el) {
        el.querySelector("details").open = true;
        el.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
        el.querySelector("summary").focus({ preventScroll: true });
      }
    });

    $("active").addEventListener("click", (e) => {
      const b = e.target.closest("[data-clear]");
      if (!b) return;
      const k = b.dataset.clear;
      if (k === "payable") state.payableOnly = true;
      else if (k === "new") state.onlyNew = false;
      else if (k === "eminent") state.eminent = false;
      else if (k === "min") state.minDiscount = 0;
      else if (k === "gcards") state.gcards = new Set(state.profileCards);
      else if (k.startsWith("src:")) state.sources.delete(k.slice(4));
      savePrefs();
      update();
    });

    // Filters sheet
    $("filters-btn").addEventListener("click", () => openDialog($("filters")));
    $("sources-btn").addEventListener("click", () => openDialog($("filters")));
    const bindSwitch = (id, key) =>
      $(id).addEventListener("change", (e) => {
        state[key] = e.target.checked;
        savePrefs();
        update();
      });
    bindSwitch("f-today", "onlyToday");
    bindSwitch("f-payable", "payableOnly");
    bindSwitch("f-new", "onlyNew");
    bindSwitch("f-eminent", "eminent");
    $("f-min").addEventListener("input", (e) => {
      state.minDiscount = Number(e.target.value);
      update();
    });
    $("f-gcards").addEventListener("click", (e) => {
      const b = e.target.closest("[data-gcard]");
      if (!b) return;
      const c = b.dataset.gcard;
      state.gcards.has(c) ? state.gcards.delete(c) : state.gcards.add(c);
      savePrefs();
      update();
    });
    $("f-sources").addEventListener("click", (e) => {
      const b = e.target.closest("[data-src]");
      if (!b) return;
      const s = b.dataset.src;
      state.sources.has(s) ? state.sources.delete(s) : state.sources.add(s);
      update();
    });
    $("f-clear").addEventListener("click", clearAll);
    $("empty-clear").addEventListener("click", clearAll);
    $("empty-days").addEventListener("click", () => {
      state.onlyToday = false;
      update();
    });
    $("retry").addEventListener("click", load);

    // Place dialog
    $("place-btn").addEventListener("click", () => {
      state.modalProvince = state.province;
      $("p-city").value = "";
      renderPlaceDialog();
      openDialog($("place"));
    });
    $("p-prov").addEventListener("change", (e) => {
      state.modalProvince = e.target.value;
      $("p-city").value = "";
      renderCityList();
    });
    $("p-city").addEventListener("input", renderCityList);
    const pickCity = async (e) => {
      const b = e.target.closest("button[data-city]");
      if (!b) return;
      $("place").close();
      state.scope = "city";
      await activateLocation(b.dataset.prov, b.dataset.city);
    };
    $("p-cities").addEventListener("click", pickCity);
    $("p-quick").addEventListener("click", pickCity);

    // Close dialogs when tapping the backdrop
    for (const d of document.querySelectorAll("dialog")) {
      d.addEventListener("click", (e) => {
        if (e.target === d) d.close();
      });
    }

    // Theme
    $("theme-btn").addEventListener("click", () => {
      const root = document.documentElement;
      const current =
        root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      const next = current === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch (_) {
        /* ignore */
      }
    });
  }

  function clearAll() {
    state.query = "";
    $("q").value = "";
    state.onlyToday = true;
    state.payableOnly = true;
    state.onlyNew = false;
    state.eminent = false;
    state.category = "all";
    state.kinds = new Set();
    state.sources = new Set();
    state.gcards = new Set(state.profileCards);
    state.minDiscount = 0;
    state.sortBy = "discount_desc";
    $("sort").value = state.sortBy;
    savePrefs();
    update();
  }

  wire();
  load().then(() => {
    $("sort").value = state.sortBy;
  });
})();
