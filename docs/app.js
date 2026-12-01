(() => {
  const DATA_URL = "data/promos.json";
  const PAGE_SIZE = 48;

  const SOURCE_LABELS = {
    modo: "MODO",
    galicia: "Galicia",
    carrefour: "Carrefour",
  };

  const PAYMENT_PRIORITY = [
    "MODO",
    "Galicia",
    "Visa",
    "Mastercard",
    "Amex",
    "Débito",
    "Todos los medios",
  ];

  const state = {
    promos: [],
    sourcesMeta: {},
    generatedAt: null,
    query: "",
    selectedSources: new Set(),
    selectedPayments: new Set(),
    minDiscount: 0,
    onlyNew: false,
    sortBy: "discount_desc",
    visibleCount: PAGE_SIZE,
  };

  const els = {
    sourceStatusList: document.getElementById("source-status-list"),
    lastUpdated: document.getElementById("last-updated"),
    searchInput: document.getElementById("search-input"),
    searchClear: document.getElementById("search-clear"),
    sourceChips: document.getElementById("source-chips"),
    paymentChips: document.getElementById("payment-chips"),
    minDiscount: document.getElementById("min-discount"),
    minDiscountValue: document.getElementById("min-discount-value"),
    onlyNewToggle: document.getElementById("only-new-toggle"),
    sortSelect: document.getElementById("sort-select"),
    resultsCount: document.getElementById("results-count"),
    resetFilters: document.getElementById("reset-filters"),
    errorBanner: document.getElementById("error-banner"),
    errorMessage: document.getElementById("error-message"),
    emptyState: document.getElementById("empty-state"),
    emptyReset: document.getElementById("empty-reset"),
    grid: document.getElementById("promos-grid"),
    loadMoreWrap: document.getElementById("load-more-wrap"),
    loadMoreBtn: document.getElementById("load-more-btn"),
    themeToggle: document.getElementById("theme-toggle"),
    themeIcon: document.getElementById("theme-icon"),
    themeLabel: document.getElementById("theme-label"),
  };

  function normalizeText(value) {
    return String(value || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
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
      year: "numeric",
    }).format(date);
  }

  function formatTimestamp(isoString) {
    if (!isoString) return "—";
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return isoString;
    return new Intl.DateTimeFormat("es-AR", {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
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

  function setupTheme() {
    const sunSvg =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="10" cy="10" r="3.5"/><path stroke-linecap="round" d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M15.3 4.7l-1.4 1.4M6.1 13.9l-1.4 1.4"/></svg>';
    const moonSvg =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7"><path stroke-linecap="round" stroke-linejoin="round" d="M16.5 12.6A6.8 6.8 0 0 1 7.4 3.5a6.8 6.8 0 1 0 9.1 9.1Z"/></svg>';

    function currentTheme() {
      const explicit = document.documentElement.getAttribute("data-theme");
      if (explicit === "dark" || explicit === "light") return explicit;
      return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }

    function paintButton() {
      const isDark = currentTheme() === "dark";
      els.themeIcon.innerHTML = isDark ? sunSvg : moonSvg;
      els.themeLabel.textContent = isDark ? "Claro" : "Oscuro";
    }

    els.themeToggle.addEventListener("click", () => {
      const next = currentTheme() === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      try {
        localStorage.setItem("radar-theme", next);
      } catch (_) {}
      paintButton();
    });

    paintButton();
  }

  function renderStatusBar() {
    els.sourceStatusList.innerHTML = "";
    const entries = Object.entries(state.sourcesMeta || {});
    if (entries.length === 0) {
      const pill = document.createElement("span");
      pill.className = "status-pill";
      pill.textContent = "Sin estado de fuentes";
      els.sourceStatusList.appendChild(pill);
    } else {
      for (const [source, info] of entries) {
        const isOk = info && info.status === "ok";
        const pill = document.createElement("span");
        pill.className = "status-pill";
        if (info && info.error) {
          pill.title = info.error;
        }

        const dot = document.createElement("span");
        dot.className = `status-dot ${isOk ? "status-dot--ok" : "status-dot--error"}`;

        const label = SOURCE_LABELS[source] || source;
        const count = Number(info?.count ?? 0);
        const text = document.createTextNode(
          isOk ? `${label}: ${count}` : `${label}: error (${count})`
        );

        pill.append(dot, text);
        els.sourceStatusList.appendChild(pill);
      }
    }

    els.lastUpdated.textContent = `Última actualización: ${formatTimestamp(state.generatedAt)}`;
  }

  function renderChips() {
    // Source chips
    els.sourceChips.innerHTML = "";
    const sourceCounts = new Map();
    for (const p of state.promos) {
      sourceCounts.set(p.source, (sourceCounts.get(p.source) || 0) + 1);
    }

    const sourceKeys = Object.keys(state.sourcesMeta || {});
    for (const key of sourceCounts.keys()) {
      if (!sourceKeys.includes(key)) sourceKeys.push(key);
    }

    for (const source of sourceKeys) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.setAttribute("aria-pressed", String(state.selectedSources.has(source)));
      btn.innerHTML = `${SOURCE_LABELS[source] || source} <span class="chip-count">${sourceCounts.get(source) || 0}</span>`;
      btn.addEventListener("click", () => {
        if (state.selectedSources.has(source)) {
          state.selectedSources.delete(source);
        } else {
          state.selectedSources.add(source);
        }
        state.visibleCount = PAGE_SIZE;
        renderChips();
        renderList();
      });
      els.sourceChips.appendChild(btn);
    }

    // Payment method chips
    els.paymentChips.innerHTML = "";
    const paymentCounts = new Map();
    for (const p of state.promos) {
      for (const method of p.payment_methods || []) {
        paymentCounts.set(method, (paymentCounts.get(method) || 0) + 1);
      }
    }

    const methods = Array.from(paymentCounts.keys()).sort((a, b) => {
      const ia = PAYMENT_PRIORITY.indexOf(a);
      const ib = PAYMENT_PRIORITY.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.localeCompare(b, "es");
    });

    for (const method of methods) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.setAttribute("aria-pressed", String(state.selectedPayments.has(method)));
      btn.innerHTML = `${method} <span class="chip-count">${paymentCounts.get(method) || 0}</span>`;
      btn.addEventListener("click", () => {
        if (state.selectedPayments.has(method)) {
          state.selectedPayments.delete(method);
        } else {
          state.selectedPayments.add(method);
        }
        state.visibleCount = PAGE_SIZE;
        renderChips();
        renderList();
      });
      els.paymentChips.appendChild(btn);
    }
  }

  function hasActiveFilters() {
    return (
      state.query.trim().length > 0 ||
      state.selectedSources.size > 0 ||
      state.selectedPayments.size > 0 ||
      state.minDiscount > 0 ||
      state.onlyNew
    );
  }

  function getFilteredPromos() {
    const tokens = normalizeText(state.query).trim().split(/\s+/).filter(Boolean);

    const filtered = state.promos.filter((promo) => {
      if (state.selectedSources.size > 0 && !state.selectedSources.has(promo.source)) {
        return false;
      }

      if (state.selectedPayments.size > 0) {
        const methods = promo.payment_methods || [];
        const matchesPayment = methods.some((m) => state.selectedPayments.has(m));
        if (!matchesPayment) return false;
      }

      if (state.minDiscount > 0) {
        const pct = Number(promo.discount_pct || 0);
        if (pct < state.minDiscount) return false;
      }

      if (state.onlyNew && !promo.is_new) {
        return false;
      }

      if (tokens.length > 0) {
        const haystack = promo._searchText;
        for (const token of tokens) {
          if (!haystack.includes(token)) return false;
        }
      }

      return true;
    });

    filtered.sort((a, b) => {
      switch (state.sortBy) {
        case "expiring_soon": {
          const da = a.valid_until || "9999-12-31";
          const db = b.valid_until || "9999-12-31";
          if (da !== db) return da.localeCompare(db);
          return (b.discount_pct || 0) - (a.discount_pct || 0);
        }
        case "installments_desc": {
          const ia = a.installments || 0;
          const ib = b.installments || 0;
          if (ib !== ia) return ib - ia;
          return (b.discount_pct || 0) - (a.discount_pct || 0);
        }
        case "merchant_asc":
          return a.merchant.localeCompare(b.merchant, "es", { sensitivity: "base" });
        case "discount_desc":
        default: {
          const pa = a.discount_pct || 0;
          const pb = b.discount_pct || 0;
          if (pb !== pa) return pb - pa;
          const ia = a.installments || 0;
          const ib = b.installments || 0;
          if (ib !== ia) return ib - ia;
          return a.merchant.localeCompare(b.merchant, "es", { sensitivity: "base" });
        }
      }
    });

    return filtered;
  }

  function createCard(promo) {
    const card = document.createElement("article");
    card.className = "promo-card";

    // Top row
    const top = document.createElement("div");
    top.className = "card-top";

    const sourceBadge = document.createElement("span");
    sourceBadge.className = `source-badge source-badge--${promo.source}`;
    sourceBadge.textContent = SOURCE_LABELS[promo.source] || promo.source;
    top.appendChild(sourceBadge);

    if (promo.is_new) {
      const newBadge = document.createElement("span");
      newBadge.className = "badge-new";
      newBadge.textContent = "NUEVA";
      top.appendChild(newBadge);
    }

    if (promo.category) {
      const cat = document.createElement("span");
      cat.className = "badge-category";
      cat.textContent = promo.category;
      cat.title = promo.category;
      top.appendChild(cat);
    }

    // Body
    const body = document.createElement("div");
    body.className = "card-body";

    const main = document.createElement("div");
    main.className = "card-main";

    const headline = document.createElement("div");
    headline.className = "card-headline";

    if (promo.discount_pct) {
      const pct = document.createElement("span");
      pct.className = "discount-figure";
      pct.textContent = `${promo.discount_pct}% OFF`;
      headline.appendChild(pct);
    } else if (promo.installments) {
      const cuotas = document.createElement("span");
      cuotas.className = "discount-figure";
      cuotas.textContent = `${promo.installments} cuotas`;
      headline.appendChild(cuotas);
    }

    if (promo.discount_pct && promo.installments) {
      const extraCuotas = document.createElement("span");
      extraCuotas.className = "installments-pill";
      extraCuotas.textContent = `Hasta ${promo.installments} cuotas`;
      headline.appendChild(extraCuotas);
    }

    if (headline.childElementCount > 0) {
      main.appendChild(headline);
    }

    const heading = document.createElement("h3");
    heading.className = "card-merchant";
    const isProductCard = promo.source === "carrefour";
    heading.textContent = isProductCard ? promo.title : promo.merchant;
    main.appendChild(heading);

    if (promo.benefit) {
      const benefit = document.createElement("p");
      benefit.className = "card-benefit";
      benefit.textContent = promo.benefit;
      main.appendChild(benefit);
    }

    body.appendChild(main);

    if (promo.image) {
      const img = document.createElement("img");
      img.className = "card-thumb";
      img.src = promo.image;
      img.alt = promo.title;
      img.loading = "lazy";
      img.decoding = "async";
      img.addEventListener("error", () => img.remove());
      body.appendChild(img);
    }

    // Meta
    const meta = document.createElement("div");
    meta.className = "card-meta";

    const infoLine = document.createElement("div");
    infoLine.className = "meta-line";

    if (promo.days) {
      const daysEl = document.createElement("span");
      daysEl.className = "meta-item";
      daysEl.textContent = `Días: ${promo.days}`;
      infoLine.appendChild(daysEl);
    }

    if (promo.valid_until) {
      const remaining = daysUntil(promo.valid_until);
      const validEl = document.createElement("span");
      validEl.className = "meta-item tabular";
      if (remaining !== null && remaining <= 7) {
        validEl.classList.add("meta-item--urgent");
        if (remaining === 0) {
          validEl.textContent = "Vence hoy";
        } else if (remaining === 1) {
          validEl.textContent = "Vence mañana";
        } else {
          validEl.textContent = `Vence en ${remaining} días (${formatDateShort(promo.valid_until)})`;
        }
      } else {
        validEl.textContent = `Hasta ${formatDateShort(promo.valid_until)}`;
      }
      infoLine.appendChild(validEl);
    }

    if (infoLine.childElementCount > 0) {
      meta.appendChild(infoLine);
    }

    if (promo.payment_methods && promo.payment_methods.length > 0) {
      const tags = document.createElement("div");
      tags.className = "payment-tags";
      for (const method of promo.payment_methods) {
        const tag = document.createElement("span");
        tag.className = "payment-tag";
        tag.textContent = method;
        tags.appendChild(tag);
      }
      meta.appendChild(tags);
    }

    // Footer
    const footer = document.createElement("div");
    footer.className = "card-footer";

    if (isProductCard) {
      const sub = document.createElement("span");
      sub.className = "card-submerchant";
      sub.textContent = promo.merchant;
      footer.appendChild(sub);
    }

    const link = document.createElement("a");
    link.className = "card-link";
    link.href = promo.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Ver promo ↗";
    footer.appendChild(link);

    card.append(top, body, meta, footer);
    return card;
  }

  function renderList() {
    const filtered = getFilteredPromos();
    const total = state.promos.length;
    const shown = Math.min(state.visibleCount, filtered.length);

    els.resetFilters.hidden = !hasActiveFilters();
    els.resultsCount.textContent =
      filtered.length === total
        ? `Mostrando ${shown} de ${total} promociones`
        : `Mostrando ${shown} de ${filtered.length} resultados (${total} totales)`;

    els.grid.innerHTML = "";

    if (filtered.length === 0) {
      els.emptyState.hidden = false;
      els.loadMoreWrap.hidden = true;
      return;
    }

    els.emptyState.hidden = true;
    const fragment = document.createDocumentFragment();
    for (let i = 0; i < shown; i += 1) {
      fragment.appendChild(createCard(filtered[i]));
    }
    els.grid.appendChild(fragment);

    const remaining = filtered.length - shown;
    if (remaining > 0) {
      els.loadMoreWrap.hidden = false;
      els.loadMoreBtn.textContent = `Cargar más promociones (quedan ${remaining})`;
    } else {
      els.loadMoreWrap.hidden = true;
    }
  }

  function resetAllFilters() {
    state.query = "";
    state.selectedSources.clear();
    state.selectedPayments.clear();
    state.minDiscount = 0;
    state.onlyNew = false;
    state.visibleCount = PAGE_SIZE;

    els.searchInput.value = "";
    els.searchClear.hidden = true;
    els.minDiscount.value = "0";
    els.minDiscountValue.textContent = "Todos";
    els.onlyNewToggle.checked = false;

    renderChips();
    renderList();
  }

  function bindEvents() {
    let searchTimer = null;
    els.searchInput.addEventListener("input", (event) => {
      const value = event.target.value;
      els.searchClear.hidden = value.length === 0;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.query = value;
        state.visibleCount = PAGE_SIZE;
        renderList();
      }, 120);
    });

    els.searchClear.addEventListener("click", () => {
      els.searchInput.value = "";
      els.searchClear.hidden = true;
      state.query = "";
      state.visibleCount = PAGE_SIZE;
      renderList();
      els.searchInput.focus();
    });

    els.minDiscount.addEventListener("input", (event) => {
      const value = Number(event.target.value || 0);
      state.minDiscount = value;
      els.minDiscountValue.textContent = value === 0 ? "Todos" : `≥ ${value}%`;
      state.visibleCount = PAGE_SIZE;
      renderList();
    });

    els.onlyNewToggle.addEventListener("change", (event) => {
      state.onlyNew = Boolean(event.target.checked);
      state.visibleCount = PAGE_SIZE;
      renderList();
    });

    els.sortSelect.addEventListener("change", (event) => {
      state.sortBy = event.target.value;
      state.visibleCount = PAGE_SIZE;
      renderList();
    });

    els.resetFilters.addEventListener("click", resetAllFilters);
    els.emptyReset.addEventListener("click", resetAllFilters);

    els.loadMoreBtn.addEventListener("click", () => {
      state.visibleCount += PAGE_SIZE;
      renderList();
    });
  }

  async function init() {
    setupTheme();
    bindEvents();

    try {
      const response = await fetch(DATA_URL, { cache: "no-cache" });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const payload = await response.json();
      state.generatedAt = payload.generated_at || null;
      state.sourcesMeta = payload.sources || {};
      state.promos = (payload.promos || []).map((promo) => ({
        ...promo,
        _searchText: normalizeText(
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

      els.errorBanner.hidden = true;
      renderStatusBar();
      renderChips();
      renderList();
    } catch (error) {
      els.resultsCount.textContent = "Error al cargar datos";
      els.errorBanner.hidden = false;
      els.errorMessage.textContent = `No se pudo leer ${DATA_URL} (${error.message}).`;
    }
  }

  init();
})();
