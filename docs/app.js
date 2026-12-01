(() => {
  "use strict";

  const DATA_URL = "data/promos.json";
  const PAGE_SIZE = 40;
  const SEARCH_DEBOUNCE_MS = 150;
  const URGENT_EXPIRY_DAYS = 3;

  const SOURCE_LABELS = {
    modo: "MODO",
    galicia: "Galicia",
    carrefour: "Carrefour",
  };

  const PAYMENT_PRIORITY = [
    "MODO",
    "Galicia",
    "Mercado Pago",
    "Visa",
    "Mastercard",
    "Amex",
    "Débito",
    "Todos los medios",
  ];

  // Weekday names indexed by Date.prototype.getDay() (0 = Sunday .. 6 = Saturday)
  const WEEKDAYS_ES = [
    "domingo",
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
  ];

  const WEEKDAY_INDEX = {
    domingo: 0,
    lunes: 1,
    martes: 2,
    miercoles: 3,
    jueves: 4,
    viernes: 5,
    sabado: 6,
  };

  // Single table mapping quick-category chips to category & merchant keywords.
  // Order matters when resolving a promo's primary quick category.
  const QUICK_CATEGORIES = [
    {
      id: "supermercados",
      label: "Supermercados",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4h2l2 9h8.5l2-6.5H6"/><circle cx="8.5" cy="16.5" r="1.2"/><circle cx="14.5" cy="16.5" r="1.2"/></svg>',
      categoryKeywords: ["supermercado", "almacen", "desayuno", "merienda", "lacteo", "fresco", "bebida", "limpieza"],
      merchantKeywords: ["coto", "jumbo", "dia", "changomas", "carrefour", "disco", "vea", "makro", "vital", "libertad", "josimar", "mayorista nini", "mercado municipal", "granja benedetti", "masgo"],
    },
    {
      id: "comida",
      label: "Comida/Delivery",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 3v6a2 2 0 0 0 4 0V3M7 3v14M14 3v14M14 3c2 0 2.5 2 2.5 4.5S15.5 11 14 11"/></svg>',
      categoryKeywords: ["gastronomia", "comida", "delivery", "restaurante", "heladeria"],
      merchantKeywords: ["pedidosya", "rappi", "mcdonald", "burger king", "mostaza", "starbucks", "freddo", "lucciano"],
    },
    {
      id: "farmacia",
      label: "Farmacia",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="14" height="14" rx="3"/><path d="M10 6.5v7M6.5 10h7"/></svg>',
      categoryKeywords: ["farmacia", "perfumeria", "salud y bienestar"],
      merchantKeywords: ["farmacity", "farmaplus", "farma plus", "simplicity", "openfarma", "selma"],
    },
    {
      id: "combustible",
      label: "Combustible",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 17V5a2 2 0 0 1 2-2h5a2 2 0 0 1 2 2v12M3 17h11M13 7h1.5a1.5 1.5 0 0 1 1.5 1.5V13a1.5 1.5 0 0 0 1.5 1.5h0a1.5 1.5 0 0 0 1.5-1.5V7.5L16.5 5"/></svg>',
      categoryKeywords: ["combustible", "nafta"],
      merchantKeywords: ["ypf", "shell", "axion", "puma energy"],
    },
    {
      id: "indumentaria",
      label: "Indumentaria",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 3.5l3 2 3-2 4 2.5-1.8 3.2-2.2-1V17H7V8.2l-2.2 1L3 6z"/></svg>',
      categoryKeywords: ["indumentaria", "shopping", "calzado", "moda"],
      merchantKeywords: ["47 street", "showsport", "dexter", "sporting", "stock center", "adidas", "nike"],
    },
    {
      id: "tecnologia",
      label: "Tecnología",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="14" height="10" rx="2"/><path d="M7 17h6M10 14v3"/></svg>',
      categoryKeywords: ["electronica", "electro y tecnologia", "tecnologia"],
      merchantKeywords: ["fravega", "cetrogar", "musimundo", "megatone", "naldo", "electro"],
    },
    {
      id: "entretenimiento",
      label: "Entretenimiento",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v1.5a1.5 1.5 0 0 0 0 3V13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-1.5a1.5 1.5 0 0 0 0-3Z"/></svg>',
      categoryKeywords: ["entretenimiento", "cine", "teatro"],
      merchantKeywords: ["cinema", "cinemark", "hoyts", "showcase", "primavera sound", "teatro"],
    },
    {
      id: "all",
      label: "Todo",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="5.5" height="5.5" rx="1.2"/><rect x="11.5" y="3" width="5.5" height="5.5" rx="1.2"/><rect x="3" y="11.5" width="5.5" height="5.5" rx="1.2"/><rect x="11.5" y="11.5" width="5.5" height="5.5" rx="1.2"/></svg>',
      categoryKeywords: [],
      merchantKeywords: [],
    },
  ];

  const CARREFOUR_PRICE_RE = /\(\s*(\$[\d.]+)\s+vs\s+(\$[\d.]+)\s*\)/i;
  const DAY_RANGE_RE = /\b(domingo|lunes|martes|miercoles|jueves|viernes|sabado)\s+(?:a|al)\s+(domingo|lunes|martes|miercoles|jueves|viernes|sabado)\b/g;
  const DAY_SINGLE_RE = /\b(domingo|lunes|martes|miercoles|jueves|viernes|sabado)\b/g;

  const state = {
    promos: [],
    filteredPromos: [],
    sourcesMeta: {},
    generatedAt: null,
    todayDay: new Date().getDay(),

    // Filters (persisted to URL)
    query: "",
    onlyToday: true,
    category: "all",
    selectedPayments: new Set(),
    selectedSources: new Set(),
    minDiscount: 0,
    onlyNew: false,
    sortBy: "discount_desc",

    // Pagination & UI state
    renderedCount: 0,
    sheetOpen: false,
    popoverOpen: false,
  };

  const els = {
    lastUpdated: document.getElementById("last-updated"),
    healthBtn: document.getElementById("health-btn"),
    healthDots: document.getElementById("health-dots"),
    healthPopover: document.getElementById("health-popover"),
    healthList: document.getElementById("health-list"),
    popoverTime: document.getElementById("popover-time"),
    themeToggle: document.getElementById("theme-toggle"),
    themeIcon: document.getElementById("theme-icon"),

    searchInput: document.getElementById("search-input"),
    searchClear: document.getElementById("search-clear"),
    todayToggle: document.getElementById("today-toggle"),
    todayWeekday: document.getElementById("today-weekday"),
    categoryChips: document.getElementById("category-chips"),

    sheetBackdrop: document.getElementById("sheet-backdrop"),
    filterPanel: document.getElementById("filter-panel"),
    panelClearBtn: document.getElementById("panel-clear-btn"),
    sheetCloseBtn: document.getElementById("sheet-close-btn"),
    sheetApplyBtn: document.getElementById("sheet-apply-btn"),
    mobileFilterFab: document.getElementById("mobile-filter-fab"),
    fabLabel: document.getElementById("fab-label"),

    sortSelect: document.getElementById("sort-select"),
    minDiscount: document.getElementById("min-discount"),
    minDiscountValue: document.getElementById("min-discount-value"),
    paymentChips: document.getElementById("payment-chips"),
    sourceChips: document.getElementById("source-chips"),
    onlyNewToggle: document.getElementById("only-new-toggle"),

    resultsCount: document.getElementById("results-count"),
    clearAllBtn: document.getElementById("clear-all-btn"),
    activeFilters: document.getElementById("active-filters"),

    highlightsSection: document.getElementById("highlights-section"),
    highlightsHeading: document.getElementById("highlights-heading"),
    highlightsSub: document.getElementById("highlights-sub"),
    highlightsTrack: document.getElementById("highlights-track"),
    carouselPrev: document.getElementById("carousel-prev"),
    carouselNext: document.getElementById("carousel-next"),

    loadingState: document.getElementById("loading-state"),
    errorState: document.getElementById("error-state"),
    errorMessage: document.getElementById("error-message"),
    retryBtn: document.getElementById("retry-btn"),
    emptyState: document.getElementById("empty-state"),
    emptyHint: document.getElementById("empty-hint"),
    emptyDisableToday: document.getElementById("empty-disable-today"),
    emptyClearAll: document.getElementById("empty-clear-all"),

    listSection: document.getElementById("list-section"),
    grid: document.getElementById("promos-grid"),
    scrollSentinel: document.getElementById("scroll-sentinel"),
    loadMoreWrap: document.getElementById("load-more-wrap"),
    loadMoreBtn: document.getElementById("load-more-btn"),
  };

  let observer = null;

  /* --------------------------------------------------------------------------
     Utilities: Normalization, Weekday Parser, Categories, Dates
     -------------------------------------------------------------------------- */
  function normalize(value) {
    return String(value || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  /**
   * Parse Spanish weekday expressions such as "Todos los días", "Miércoles",
   * "Lunes y martes", "Lunes a Miércoles", "Lunes, Martes, ... y Domingo".
   * Returns a Set of weekday numbers (0..6), or null meaning "valid every day".
   */
  function parseValidWeekdays(rawDays) {
    if (!rawDays) return null;
    const text = normalize(rawDays).trim();
    if (!text || text.includes("todos los dias") || text === "todos") {
      return null;
    }

    const valid = new Set();

    // Expand ranges like "lunes a miercoles" or "jueves a domingo"
    let match;
    DAY_RANGE_RE.lastIndex = 0;
    while ((match = DAY_RANGE_RE.exec(text)) !== null) {
      const start = WEEKDAY_INDEX[match[1]];
      const end = WEEKDAY_INDEX[match[2]];
      if (start !== undefined && end !== undefined) {
        let cur = start;
        for (let step = 0; step < 7; step += 1) {
          valid.add(cur);
          if (cur === end) break;
          cur = (cur + 1) % 7;
        }
      }
    }

    // Add individually mentioned weekdays
    DAY_SINGLE_RE.lastIndex = 0;
    while ((match = DAY_SINGLE_RE.exec(text)) !== null) {
      const idx = WEEKDAY_INDEX[match[1]];
      if (idx !== undefined) valid.add(idx);
    }

    // Tolerant fallback: if unparseable, treat as valid every day
    return valid.size > 0 ? valid : null;
  }

  function resolveQuickCategory(promo) {
    const normCat = normalize(promo.category);
    const normMerchant = normalize(promo.merchant);
    const normTitle = normalize(promo.title);

    // Match explicit category first so e.g. Carrefour shampoo -> Farmacia,
    // Carrefour coffee grinder -> Tecnología, Carrefour grocery -> Supermercados.
    for (const def of QUICK_CATEGORIES) {
      if (def.id === "all") continue;
      if (normCat && def.categoryKeywords.some((kw) => normCat.includes(kw))) {
        return def.id;
      }
    }

    // Fallback to merchant / title keywords (covers MODO promos without category)
    const text = `${normMerchant} ${normTitle}`;
    for (const def of QUICK_CATEGORIES) {
      if (def.id === "all") continue;
      if (def.merchantKeywords.some((kw) => text.includes(kw))) {
        return def.id;
      }
    }

    return "other";
  }

  function parseCarrefourPrices(promo) {
    if (promo.source !== "carrefour" || !promo.benefit) return null;
    const match = CARREFOUR_PRICE_RE.exec(promo.benefit);
    if (!match) return null;
    return { newPrice: match[1], oldPrice: match[2] };
  }

  function formatRelativeTime(isoString) {
    if (!isoString) return "Sin datos de actualización";
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return "Actualizado recientemente";

    const diffSec = Math.round((Date.now() - date.getTime()) / 1000);
    if (diffSec < 60) return "Actualizado recién";
    const diffMin = Math.round(diffSec / 60);
    if (diffMin < 60) return `Actualizado hace ${diffMin} min`;
    const diffHours = Math.round(diffMin / 60);
    if (diffHours < 24) return `Actualizado hace ${diffHours} h`;
    const diffDays = Math.round(diffHours / 24);
    if (diffDays === 1) return "Actualizado ayer";
    return `Actualizado hace ${diffDays} días`;
  }

  function formatExactTimestamp(isoString) {
    if (!isoString) return "";
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return isoString;
    return new Intl.DateTimeFormat("es-AR", {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date);
  }

  function formatDateShort(isoDate) {
    if (!isoDate) return null;
    const parts = isoDate.slice(0, 10).split("-");
    if (parts.length !== 3) return isoDate;
    const date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    if (Number.isNaN(date.getTime())) return isoDate;
    return new Intl.DateTimeFormat("es-AR", {
      day: "numeric",
      month: "short",
    }).format(date);
  }

  function daysUntil(isoDate) {
    if (!isoDate) return null;
    const parts = isoDate.slice(0, 10).split("-");
    if (parts.length !== 3) return null;
    const target = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.round((target - today) / 86400000);
  }

  function getExpiryMeta(isoDate) {
    if (!isoDate) return null;
    const remaining = daysUntil(isoDate);
    if (remaining === null) return null;
    if (remaining <= 0) return { text: "Vence hoy", urgent: true };
    if (remaining === 1) return { text: "Vence mañana", urgent: true };
    if (remaining <= URGENT_EXPIRY_DAYS) {
      return { text: `Vence en ${remaining} días`, urgent: true };
    }
    return { text: `Hasta ${formatDateShort(isoDate)}`, urgent: false };
  }

  function paymentBadgeClass(method) {
    const norm = normalize(method);
    if (norm === "modo") return "pay-badge pay-badge--modo";
    if (norm === "galicia") return "pay-badge pay-badge--galicia";
    if (norm.includes("mercado pago")) return "pay-badge pay-badge--mp";
    if (norm === "carrefour") return "pay-badge pay-badge--carrefour";
    return "pay-badge";
  }

  function getCategoryLabel(catId) {
    const found = QUICK_CATEGORIES.find((c) => c.id === catId);
    return found ? found.label : catId;
  }

  /* --------------------------------------------------------------------------
     URL Query String Persistence
     -------------------------------------------------------------------------- */
  function readStateFromUrl() {
    try {
      const params = new URLSearchParams(window.location.search);

      const q = params.get("q");
      if (q) state.query = q;

      const hoy = params.get("hoy");
      if (hoy === "0" || hoy === "false") {
        state.onlyToday = false;
      } else if (hoy === "1" || hoy === "true") {
        state.onlyToday = true;
      }

      const cat = params.get("cat");
      if (cat && QUICK_CATEGORIES.some((c) => c.id === cat)) {
        state.category = cat;
      }

      const pay = params.get("pay");
      if (pay) {
        pay.split(",").map((s) => s.trim()).filter(Boolean).forEach((m) => state.selectedPayments.add(m));
      }

      const src = params.get("src");
      if (src) {
        src.split(",").map((s) => s.trim()).filter(Boolean).forEach((s) => state.selectedSources.add(s));
      }

      const min = Number(params.get("min"));
      if (!Number.isNaN(min) && min >= 0 && min <= 50) {
        state.minDiscount = Math.round(min / 5) * 5;
      }

      if (params.get("new") === "1") {
        state.onlyNew = true;
      }

      const sort = params.get("sort");
      if (sort && ["discount_desc", "expiring_soon", "newest"].includes(sort)) {
        state.sortBy = sort;
      }
    } catch (_) {
      // Ignore malformed query string
    }
  }

  function syncUrlFromState() {
    try {
      const params = new URLSearchParams();
      if (state.query.trim()) params.set("q", state.query.trim());
      if (!state.onlyToday) params.set("hoy", "0");
      if (state.category !== "all") params.set("cat", state.category);
      if (state.selectedPayments.size > 0) {
        params.set("pay", Array.from(state.selectedPayments).join(","));
      }
      if (state.selectedSources.size > 0) {
        params.set("src", Array.from(state.selectedSources).join(","));
      }
      if (state.minDiscount > 0) params.set("min", String(state.minDiscount));
      if (state.onlyNew) params.set("new", "1");
      if (state.sortBy !== "discount_desc") params.set("sort", state.sortBy);

      const qs = params.toString();
      const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
      window.history.replaceState(null, "", nextUrl);
    } catch (_) {
      // Ignore history API restrictions
    }
  }

  /* --------------------------------------------------------------------------
     Theme & Popover & Mobile Bottom Sheet Controls
     -------------------------------------------------------------------------- */
  function setupTheme() {
    const sunSvg =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="10" cy="10" r="3.6"/><path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M15.3 4.7l-1.4 1.4M6.1 13.9l-1.4 1.4"/></svg>';
    const moonSvg =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16.5 12.6A6.8 6.8 0 0 1 7.4 3.5a6.8 6.8 0 1 0 9.1 9.1Z"/></svg>';

    function currentTheme() {
      const explicit = document.documentElement.getAttribute("data-theme");
      if (explicit === "dark" || explicit === "light") return explicit;
      return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }

    function paint() {
      const isDark = currentTheme() === "dark";
      els.themeIcon.innerHTML = isDark ? sunSvg : moonSvg;
      els.themeToggle.setAttribute(
        "aria-label",
        isDark ? "Cambiar a modo claro" : "Cambiar a modo oscuro"
      );
    }

    els.themeToggle.addEventListener("click", () => {
      const next = currentTheme() === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      try {
        localStorage.setItem("radar-theme", next);
      } catch (_) {}
      paint();
    });

    paint();
  }

  function setPopoverOpen(open) {
    state.popoverOpen = open;
    els.healthPopover.hidden = !open;
    els.healthBtn.setAttribute("aria-expanded", String(open));
  }

  function setSheetOpen(open) {
    state.sheetOpen = open;
    els.filterPanel.classList.toggle("is-open", open);
    els.sheetBackdrop.hidden = !open;
    document.body.classList.toggle("sheet-open", open);
    els.mobileFilterFab.setAttribute("aria-expanded", String(open));
    if (open) {
      els.sheetCloseBtn.focus();
    } else {
      els.mobileFilterFab.focus();
    }
  }

  /* --------------------------------------------------------------------------
     Filtering & Sorting
     -------------------------------------------------------------------------- */
  function countAdvancedFilters() {
    let count = 0;
    count += state.selectedPayments.size;
    count += state.selectedSources.size;
    if (state.minDiscount > 0) count += 1;
    if (state.onlyNew) count += 1;
    if (state.sortBy !== "discount_desc") count += 1;
    return count;
  }

  function hasAnyClearableFilter() {
    return (
      state.query.trim().length > 0 ||
      state.category !== "all" ||
      state.selectedPayments.size > 0 ||
      state.selectedSources.size > 0 ||
      state.minDiscount > 0 ||
      state.onlyNew ||
      state.sortBy !== "discount_desc"
    );
  }

  function matchesBaseFilters(promo, { ignoreCategory = false } = {}) {
    if (state.onlyToday && promo._validWeekdays !== null) {
      if (!promo._validWeekdays.has(state.todayDay)) return false;
    }

    if (!ignoreCategory && state.category !== "all") {
      if (promo._quickCategory !== state.category) return false;
    }

    if (state.selectedSources.size > 0 && !state.selectedSources.has(promo.source)) {
      return false;
    }

    if (state.selectedPayments.size > 0) {
      const methods = promo.payment_methods || [];
      if (!methods.some((m) => state.selectedPayments.has(m))) return false;
    }

    if (state.minDiscount > 0 && Number(promo.discount_pct || 0) < state.minDiscount) {
      return false;
    }

    if (state.onlyNew && !promo.is_new) {
      return false;
    }

    if (state.query.trim()) {
      const tokens = normalize(state.query).trim().split(/\s+/).filter(Boolean);
      for (const token of tokens) {
        if (!promo._searchText.includes(token)) return false;
      }
    }

    return true;
  }

  function computeFilteredPromos() {
    const list = state.promos.filter((promo) => matchesBaseFilters(promo));

    list.sort((a, b) => {
      if (state.sortBy === "expiring_soon") {
        const da = a.valid_until || "9999-12-31";
        const db = b.valid_until || "9999-12-31";
        if (da !== db) return da.localeCompare(db);
        return (b.discount_pct || 0) - (a.discount_pct || 0);
      }

      if (state.sortBy === "newest") {
        if (a.is_new !== b.is_new) return a.is_new ? -1 : 1;
        const fa = a.first_seen || "";
        const fb = b.first_seen || "";
        if (fb !== fa) return fb.localeCompare(fa);
        return (b.discount_pct || 0) - (a.discount_pct || 0);
      }

      // Default: highest discount_pct first, then installments, then merchant A-Z
      const pa = a.discount_pct || 0;
      const pb = b.discount_pct || 0;
      if (pb !== pa) return pb - pa;
      const ia = a.installments || 0;
      const ib = b.installments || 0;
      if (ib !== ia) return ib - ia;
      return a.merchant.localeCompare(b.merchant, "es", { sensitivity: "base" });
    });

    state.filteredPromos = list;
  }

  /* --------------------------------------------------------------------------
     Rendering: Header Health, Categories, Sidebar/Sheet Filters, Active Chips
     -------------------------------------------------------------------------- */
  function renderHeaderHealth() {
    const exact = formatExactTimestamp(state.generatedAt);
    els.lastUpdated.textContent = formatRelativeTime(state.generatedAt);
    if (exact) {
      els.lastUpdated.title = `Actualizado el ${exact}`;
      els.popoverTime.textContent = exact;
    }

    els.healthDots.innerHTML = "";
    els.healthList.innerHTML = "";

    const entries = Object.entries(state.sourcesMeta || {});
    for (const [key, info] of entries) {
      const isOk = info && info.status === "ok";
      const label = SOURCE_LABELS[key] || key;
      const count = Number(info?.count ?? 0);

      const dot = document.createElement("span");
      dot.className = `h-dot ${isOk ? "h-dot--ok" : "h-dot--error"}`;
      dot.title = `${label}: ${isOk ? `${count} promos` : "error"}`;
      els.healthDots.appendChild(dot);

      const row = document.createElement("li");
      row.className = `health-row ${isOk ? "" : "health-row--error"}`;
      row.innerHTML = `
        <span class="health-row-left">
          <span class="h-dot ${isOk ? "h-dot--ok" : "h-dot--error"}"></span>
          <span>${label}</span>
        </span>
        <span class="health-row-meta tabular">${isOk ? `${count.toLocaleString("es-AR")} promos` : "Error al actualizar"}</span>
      `;
      if (!isOk && info?.error) {
        row.title = info.error;
      }
      els.healthList.appendChild(row);
    }
  }

  function renderCategoryChips() {
    // Count promos per quick category respecting "Hoy" & other active filters (except category itself)
    const counts = new Map();
    let total = 0;
    for (const promo of state.promos) {
      if (!matchesBaseFilters(promo, { ignoreCategory: true })) continue;
      total += 1;
      counts.set(promo._quickCategory, (counts.get(promo._quickCategory) || 0) + 1);
    }

    els.categoryChips.innerHTML = "";
    for (const cat of QUICK_CATEGORIES) {
      const count = cat.id === "all" ? total : counts.get(cat.id) || 0;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.role = "tab";
      btn.className = "cat-chip";
      btn.setAttribute("aria-selected", String(state.category === cat.id));
      btn.innerHTML = `<span class="cat-chip-icon" aria-hidden="true">${cat.icon}</span><span>${cat.label}</span><span class="cat-chip-count">${count}</span>`;
      btn.addEventListener("click", () => {
        state.category = cat.id;
        onFiltersChanged();
      });
      els.categoryChips.appendChild(btn);
    }
  }

  function renderFilterPanelControls() {
    // Sync inputs
    if (document.activeElement !== els.searchInput) {
      els.searchInput.value = state.query;
    }
    els.searchClear.hidden = state.query.length === 0;
    els.todayToggle.checked = state.onlyToday;
    els.sortSelect.value = state.sortBy;
    els.minDiscount.value = String(state.minDiscount);
    els.minDiscountValue.textContent = state.minDiscount === 0 ? "Todos" : `≥ ${state.minDiscount}%`;
    els.onlyNewToggle.checked = state.onlyNew;

    // Payment chips
    const payCounts = new Map();
    for (const promo of state.promos) {
      if (state.onlyToday && promo._validWeekdays !== null && !promo._validWeekdays.has(state.todayDay)) {
        continue;
      }
      for (const method of promo.payment_methods || []) {
        payCounts.set(method, (payCounts.get(method) || 0) + 1);
      }
    }

    const methods = Array.from(payCounts.keys()).sort((a, b) => {
      const ia = PAYMENT_PRIORITY.indexOf(a);
      const ib = PAYMENT_PRIORITY.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.localeCompare(b, "es");
    });

    els.paymentChips.innerHTML = "";
    for (const method of methods) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "f-chip";
      btn.setAttribute("aria-pressed", String(state.selectedPayments.has(method)));
      btn.innerHTML = `<span>${method}</span><span class="f-chip-count">${payCounts.get(method) || 0}</span>`;
      btn.addEventListener("click", () => {
        if (state.selectedPayments.has(method)) {
          state.selectedPayments.delete(method);
        } else {
          state.selectedPayments.add(method);
        }
        onFiltersChanged();
      });
      els.paymentChips.appendChild(btn);
    }

    // Source chips
    const sourceCounts = new Map();
    for (const promo of state.promos) {
      if (state.onlyToday && promo._validWeekdays !== null && !promo._validWeekdays.has(state.todayDay)) {
        continue;
      }
      sourceCounts.set(promo.source, (sourceCounts.get(promo.source) || 0) + 1);
    }

    const sources = Object.keys(state.sourcesMeta || {});
    for (const key of sourceCounts.keys()) {
      if (!sources.includes(key)) sources.push(key);
    }

    els.sourceChips.innerHTML = "";
    for (const source of sources) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "f-chip";
      btn.setAttribute("aria-pressed", String(state.selectedSources.has(source)));
      btn.innerHTML = `<span>${SOURCE_LABELS[source] || source}</span><span class="f-chip-count">${sourceCounts.get(source) || 0}</span>`;
      btn.addEventListener("click", () => {
        if (state.selectedSources.has(source)) {
          state.selectedSources.delete(source);
        } else {
          state.selectedSources.add(source);
        }
        onFiltersChanged();
      });
      els.sourceChips.appendChild(btn);
    }

    // Mobile FAB count + Sheet button label
    const advCount = countAdvancedFilters();
    els.fabLabel.textContent = advCount > 0 ? `Filtros (${advCount})` : "Filtros";
    els.panelClearBtn.hidden = advCount === 0;
  }

  function renderActiveFilterChips() {
    const chips = [];

    if (state.query.trim()) {
      chips.push({
        label: `“${state.query.trim()}”`,
        remove: () => {
          state.query = "";
          onFiltersChanged();
        },
      });
    }

    if (state.category !== "all") {
      chips.push({
        label: getCategoryLabel(state.category),
        remove: () => {
          state.category = "all";
          onFiltersChanged();
        },
      });
    }

    for (const method of state.selectedPayments) {
      chips.push({
        label: method,
        remove: () => {
          state.selectedPayments.delete(method);
          onFiltersChanged();
        },
      });
    }

    for (const source of state.selectedSources) {
      chips.push({
        label: SOURCE_LABELS[source] || source,
        remove: () => {
          state.selectedSources.delete(source);
          onFiltersChanged();
        },
      });
    }

    if (state.minDiscount > 0) {
      chips.push({
        label: `≥ ${state.minDiscount}%`,
        remove: () => {
          state.minDiscount = 0;
          onFiltersChanged();
        },
      });
    }

    if (state.onlyNew) {
      chips.push({
        label: "Solo nuevas",
        remove: () => {
          state.onlyNew = false;
          onFiltersChanged();
        },
      });
    }

    els.activeFilters.innerHTML = "";
    if (chips.length === 0) {
      els.activeFilters.hidden = true;
    } else {
      els.activeFilters.hidden = false;
      for (const chip of chips) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "active-chip";
        btn.setAttribute("aria-label", `Quitar filtro ${chip.label}`);
        btn.innerHTML = `<span>${chip.label}</span><span aria-hidden="true">×</span>`;
        btn.addEventListener("click", chip.remove);
        els.activeFilters.appendChild(btn);
      }
    }

    els.clearAllBtn.hidden = !hasAnyClearableFilter();
  }

  /* --------------------------------------------------------------------------
     Rendering: Highlights Carousel ("Lo mejor de hoy")
     -------------------------------------------------------------------------- */
  function renderHighlights() {
    // Pick top 6 promos with an explicit discount_pct from the active filtered set
    const candidates = state.filteredPromos
      .filter((p) => Number(p.discount_pct || 0) > 0)
      .slice()
      .sort((a, b) => {
        if ((b.discount_pct || 0) !== (a.discount_pct || 0)) {
          return (b.discount_pct || 0) - (a.discount_pct || 0);
        }
        return (b.installments || 0) - (a.installments || 0);
      });

    // Diversify merchants slightly so one chain with 10 entries doesn't take all 6 slots
    const topSix = [];
    const merchantCounts = new Map();
    for (const promo of candidates) {
      const key = normalize(promo.merchant);
      const count = merchantCounts.get(key) || 0;
      if (count >= 2 && candidates.length > 10) continue;
      merchantCounts.set(key, count + 1);
      topSix.push(promo);
      if (topSix.length === 6) break;
    }

    // Hide highlights when user is narrowing to a tiny search result set
    if (topSix.length < 2 || (state.query.trim() && state.filteredPromos.length <= 6)) {
      els.highlightsSection.hidden = true;
      return;
    }

    const weekdayName = WEEKDAYS_ES[state.todayDay];
    const catSuffix = state.category !== "all" ? ` en ${getCategoryLabel(state.category)}` : "";
    els.highlightsHeading.textContent = state.onlyToday
      ? `Lo mejor de hoy${catSuffix}`
      : `Mayores descuentos${catSuffix}`;
    els.highlightsSub.textContent = state.onlyToday
      ? `Top ${topSix.length} promos vigentes este ${weekdayName}`
      : `Top ${topSix.length} descuentos disponibles`;

    els.highlightsTrack.innerHTML = "";
    const fragment = document.createDocumentFragment();

    for (const promo of topSix) {
      const card = document.createElement("a");
      card.className = "hero-card";
      card.href = promo.url;
      card.target = "_blank";
      card.rel = "noopener noreferrer";

      const isCarrefour = promo.source === "carrefour";
      const prices = promo._prices;
      const expiry = getExpiryMeta(promo.valid_until);

      // Top row: discount pill + source/new badge
      const top = document.createElement("div");
      top.className = "hero-top";

      const disc = document.createElement("span");
      disc.className = "hero-discount";
      disc.innerHTML = `${promo.discount_pct}% <small>OFF</small>`;
      top.appendChild(disc);

      const srcBadge = document.createElement("span");
      srcBadge.className = paymentBadgeClass(SOURCE_LABELS[promo.source] || promo.source);
      srcBadge.textContent = SOURCE_LABELS[promo.source] || promo.source;
      top.appendChild(srcBadge);

      // Body
      const body = document.createElement("div");
      body.className = "hero-body";

      const copy = document.createElement("div");
      const title = document.createElement("h3");
      title.className = "hero-merchant";
      title.textContent = isCarrefour ? promo.title : promo.merchant;
      copy.appendChild(title);

      if (prices) {
        const priceRow = document.createElement("div");
        priceRow.className = "price-row";
        priceRow.innerHTML = `<span class="price-new">${prices.newPrice}</span><span class="price-old">${prices.oldPrice}</span>`;
        copy.appendChild(priceRow);
      } else {
        const benefit = document.createElement("p");
        benefit.className = "hero-benefit";
        benefit.textContent = promo.benefit;
        copy.appendChild(benefit);
      }

      body.appendChild(copy);

      if (isCarrefour && promo.image) {
        const img = document.createElement("img");
        img.className = "hero-thumb";
        img.src = promo.image;
        img.alt = "";
        img.loading = "lazy";
        img.decoding = "async";
        img.addEventListener("error", () => img.remove());
        body.appendChild(img);
      }

      // Footer
      const footer = document.createElement("div");
      footer.className = "hero-footer";

      const meta = document.createElement("span");
      if (expiry) {
        meta.textContent = expiry.text;
        if (expiry.urgent) meta.className = "meta-pill meta-pill--urgent";
      } else if (promo.days) {
        meta.textContent = promo.days;
      } else {
        meta.textContent = promo.category || "Vigente hoy";
      }

      const cta = document.createElement("span");
      cta.className = "hero-cta";
      cta.textContent = "Ver promo ↗";

      footer.append(meta, cta);
      card.append(top, body, footer);
      fragment.appendChild(card);
    }

    els.highlightsTrack.appendChild(fragment);
    els.highlightsSection.hidden = false;
  }

  /* --------------------------------------------------------------------------
     Rendering: Compact Main Promo Cards + Incremental Pagination
     -------------------------------------------------------------------------- */
  function createPromoCard(promo) {
    const card = document.createElement("article");
    card.className = "promo-card";

    const isCarrefour = promo.source === "carrefour";
    const prices = promo._prices;
    const expiry = getExpiryMeta(promo.valid_until);

    const row = document.createElement("div");
    row.className = "card-row";

    // Left visual: Product image (Carrefour) OR Big discount/installments badge
    if (isCarrefour && promo.image) {
      const thumbWrap = document.createElement("div");
      thumbWrap.className = "product-thumb-wrap";

      const img = document.createElement("img");
      img.className = "product-thumb";
      img.src = promo.image;
      img.alt = promo.title;
      img.loading = "lazy";
      img.decoding = "async";
      img.addEventListener("error", () => {
        img.remove();
      });
      thumbWrap.appendChild(img);

      if (promo.discount_pct) {
        const badge = document.createElement("span");
        badge.className = "thumb-pct";
        badge.textContent = `-${promo.discount_pct}%`;
        thumbWrap.appendChild(badge);
      }
      row.appendChild(thumbWrap);
    } else {
      const badge = document.createElement("div");
      if (promo.discount_pct) {
        badge.className = "discount-badge";
        badge.innerHTML = `<span class="discount-num">${promo.discount_pct}%</span><span class="discount-unit">OFF</span>`;
      } else if (promo.installments) {
        badge.className = "discount-badge discount-badge--installments";
        badge.innerHTML = `<span class="discount-num">${promo.installments}</span><span class="discount-unit">cuotas</span>`;
      } else {
        badge.className = "discount-badge discount-badge--installments";
        badge.innerHTML = `<span class="discount-num">★</span><span class="discount-unit">Promo</span>`;
      }
      row.appendChild(badge);
    }

    // Main content
    const content = document.createElement("div");
    content.className = "card-content";

    const titleRow = document.createElement("div");
    titleRow.className = "card-title-row";

    const merchantEl = document.createElement("h3");
    merchantEl.className = "card-merchant";
    merchantEl.textContent = isCarrefour ? promo.title : promo.merchant;
    titleRow.appendChild(merchantEl);

    if (promo.is_new) {
      const newTag = document.createElement("span");
      newTag.className = "badge-new";
      newTag.textContent = "NUEVA";
      titleRow.appendChild(newTag);
    }
    content.appendChild(titleRow);

    if (prices) {
      const priceRow = document.createElement("div");
      priceRow.className = "price-row";
      priceRow.innerHTML = `<span class="price-new">${prices.newPrice}</span><span class="price-old">${prices.oldPrice}</span>`;
      content.appendChild(priceRow);
    } else if (promo.benefit) {
      const benefitEl = document.createElement("p");
      benefitEl.className = "card-benefit";
      benefitEl.textContent = promo.benefit;
      content.appendChild(benefitEl);
    }

    // Days + Expiry meta line
    const metaRow = document.createElement("div");
    metaRow.className = "card-meta-row";

    if (promo.days) {
      const daysEl = document.createElement("span");
      daysEl.className = "meta-pill";
      daysEl.textContent = promo.days;
      metaRow.appendChild(daysEl);
    } else if (isCarrefour && promo.category) {
      const catEl = document.createElement("span");
      catEl.className = "meta-pill";
      catEl.textContent = promo.category;
      metaRow.appendChild(catEl);
    }

    if (expiry) {
      const expEl = document.createElement("span");
      expEl.className = expiry.urgent ? "meta-pill meta-pill--urgent tabular" : "meta-pill tabular";
      expEl.textContent = expiry.text;
      metaRow.appendChild(expEl);
    }

    if (metaRow.childElementCount > 0) {
      content.appendChild(metaRow);
    }

    row.appendChild(content);

    // Bottom bar: payment badges + CTA link
    const bottom = document.createElement("div");
    bottom.className = "card-bottom";

    const payWrap = document.createElement("div");
    payWrap.className = "pay-badges";

    if (isCarrefour) {
      const cfBadge = document.createElement("span");
      cfBadge.className = "pay-badge pay-badge--carrefour";
      cfBadge.textContent = "Carrefour";
      payWrap.appendChild(cfBadge);
    }

    const methods = (promo.payment_methods || []).slice(0, 4);
    for (const method of methods) {
      const tag = document.createElement("span");
      tag.className = paymentBadgeClass(method);
      tag.textContent = method;
      payWrap.appendChild(tag);
    }

    const link = document.createElement("a");
    link.className = "card-link";
    link.href = promo.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = isCarrefour ? "Ver oferta ↗" : "Ver promo ↗";

    bottom.append(payWrap, link);
    card.append(row, bottom);
    return card;
  }

  function appendNextBatch() {
    const total = state.filteredPromos.length;
    if (state.renderedCount >= total) {
      els.loadMoreWrap.hidden = true;
      return;
    }

    const nextEnd = Math.min(state.renderedCount + PAGE_SIZE, total);
    const fragment = document.createDocumentFragment();
    for (let i = state.renderedCount; i < nextEnd; i += 1) {
      fragment.appendChild(createPromoCard(state.filteredPromos[i]));
    }
    els.grid.appendChild(fragment);
    state.renderedCount = nextEnd;

    const remaining = total - state.renderedCount;
    if (remaining > 0) {
      els.loadMoreWrap.hidden = false;
      els.loadMoreBtn.textContent = `Cargar más (quedan ${remaining.toLocaleString("es-AR")})`;
    } else {
      els.loadMoreWrap.hidden = true;
    }
  }

  function renderResults() {
    const total = state.filteredPromos.length;
    const allCount = state.promos.length;
    const weekdayName = WEEKDAYS_ES[state.todayDay];

    if (total === 0) {
      els.resultsCount.textContent = "0 promociones";
    } else if (state.onlyToday) {
      els.resultsCount.textContent = `${total.toLocaleString("es-AR")} promos para hoy (${weekdayName})`;
    } else {
      els.resultsCount.textContent = `${total.toLocaleString("es-AR")} de ${allCount.toLocaleString("es-AR")} promociones`;
    }

    els.sheetApplyBtn.textContent =
      total === 1 ? "Ver 1 resultado" : `Ver ${total.toLocaleString("es-AR")} resultados`;

    renderActiveFilterChips();
    renderHighlights();

    els.grid.innerHTML = "";
    state.renderedCount = 0;

    if (total === 0) {
      els.emptyState.hidden = false;
      els.emptyDisableToday.hidden = !state.onlyToday;
      els.emptyHint.textContent = state.onlyToday
        ? `No encontramos promos vigentes este ${weekdayName} con estos filtros. Probá desactivar “Hoy” o limpiar los filtros.`
        : "Probá bajar el descuento mínimo, limpiar la búsqueda o elegir otra categoría.";
      els.listSection.hidden = true;
      return;
    }

    els.emptyState.hidden = true;
    els.listSection.hidden = false;
    appendNextBatch();
  }

  function onFiltersChanged() {
    computeFilteredPromos();
    renderCategoryChips();
    renderFilterPanelControls();
    renderResults();
    syncUrlFromState();
  }

  function clearAdvancedFilters() {
    state.selectedPayments.clear();
    state.selectedSources.clear();
    state.minDiscount = 0;
    state.onlyNew = false;
    state.sortBy = "discount_desc";
    onFiltersChanged();
  }

  function clearAllFilters() {
    state.query = "";
    state.category = "all";
    state.selectedPayments.clear();
    state.selectedSources.clear();
    state.minDiscount = 0;
    state.onlyNew = false;
    state.sortBy = "discount_desc";
    onFiltersChanged();
  }

  /* --------------------------------------------------------------------------
     Event Binding & Infinite Scroll Observer
     -------------------------------------------------------------------------- */
  function setupObserver() {
    if (!("IntersectionObserver" in window)) return;
    observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          appendNextBatch();
        }
      },
      { rootMargin: "320px 0px" }
    );
    observer.observe(els.scrollSentinel);
  }

  function bindEvents() {
    // Health popover
    els.healthBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      setPopoverOpen(!state.popoverOpen);
    });

    document.addEventListener("click", (event) => {
      if (state.popoverOpen && !els.healthPopover.contains(event.target) && !els.healthBtn.contains(event.target)) {
        setPopoverOpen(false);
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (state.popoverOpen) setPopoverOpen(false);
        if (state.sheetOpen) setSheetOpen(false);
      }
    });

    // Search with 150ms debounce
    let searchTimer = null;
    els.searchInput.addEventListener("input", (event) => {
      const value = event.target.value;
      els.searchClear.hidden = value.length === 0;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.query = value;
        onFiltersChanged();
      }, SEARCH_DEBOUNCE_MS);
    });

    els.searchClear.addEventListener("click", () => {
      state.query = "";
      els.searchInput.value = "";
      els.searchClear.hidden = true;
      onFiltersChanged();
      els.searchInput.focus();
    });

    // Hoy toggle
    els.todayToggle.addEventListener("change", (event) => {
      state.onlyToday = Boolean(event.target.checked);
      onFiltersChanged();
    });

    // Mobile bottom sheet
    els.mobileFilterFab.addEventListener("click", () => setSheetOpen(true));
    els.sheetCloseBtn.addEventListener("click", () => setSheetOpen(false));
    els.sheetApplyBtn.addEventListener("click", () => setSheetOpen(false));
    els.sheetBackdrop.addEventListener("click", () => setSheetOpen(false));

    // Sidebar/sheet controls
    els.sortSelect.addEventListener("change", (event) => {
      state.sortBy = event.target.value;
      onFiltersChanged();
    });

    els.minDiscount.addEventListener("input", (event) => {
      state.minDiscount = Number(event.target.value || 0);
      onFiltersChanged();
    });

    els.onlyNewToggle.addEventListener("change", (event) => {
      state.onlyNew = Boolean(event.target.checked);
      onFiltersChanged();
    });

    els.panelClearBtn.addEventListener("click", clearAdvancedFilters);
    els.clearAllBtn.addEventListener("click", clearAllFilters);
    els.emptyClearAll.addEventListener("click", clearAllFilters);

    els.emptyDisableToday.addEventListener("click", () => {
      state.onlyToday = false;
      onFiltersChanged();
    });

    // Desktop carousel scroll arrows
    els.carouselPrev.addEventListener("click", () => {
      els.highlightsTrack.scrollBy({ left: -320, behavior: "smooth" });
    });
    els.carouselNext.addEventListener("click", () => {
      els.highlightsTrack.scrollBy({ left: 320, behavior: "smooth" });
    });

    // Fallback manual load more
    els.loadMoreBtn.addEventListener("click", appendNextBatch);

    // Retry on error
    els.retryBtn.addEventListener("click", loadPromos);
  }

  /* --------------------------------------------------------------------------
     Data Loading & Initialization
     -------------------------------------------------------------------------- */
  async function loadPromos() {
    els.loadingState.hidden = false;
    els.errorState.hidden = true;
    els.emptyState.hidden = true;
    els.listSection.hidden = true;
    els.highlightsSection.hidden = true;

    try {
      const response = await fetch(DATA_URL, { cache: "no-cache" });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const payload = await response.json();
      state.generatedAt = payload.generated_at || null;
      state.sourcesMeta = payload.sources || {};

      // Precompute normalized search text, weekday bitset, quick category & prices once in memory
      state.promos = (payload.promos || []).map((promo) => ({
        ...promo,
        _validWeekdays: parseValidWeekdays(promo.days),
        _quickCategory: resolveQuickCategory(promo),
        _prices: parseCarrefourPrices(promo),
        _searchText: normalize(
          [
            promo.merchant,
            promo.title,
            promo.category,
            promo.benefit,
            promo.days,
            promo.source,
            ...(promo.payment_methods || []),
          ].join(" ")
        ),
      }));

      els.loadingState.hidden = true;
      renderHeaderHealth();
      onFiltersChanged();
    } catch (error) {
      els.loadingState.hidden = true;
      els.errorState.hidden = false;
      els.resultsCount.textContent = "Error al cargar";
      els.errorMessage.textContent = `No se pudo leer ${DATA_URL} (${error.message}).`;
    }
  }

  function init() {
    els.todayWeekday.textContent = WEEKDAYS_ES[state.todayDay];
    readStateFromUrl();
    setupTheme();
    bindEvents();
    setupObserver();
    loadPromos();
  }

  init();
})();
