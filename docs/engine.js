(() => {
  "use strict";

  /* ==========================================================================
     PART 1: PURE DATA, LOCATION, CARD & FILTER LOGIC (RadarEngine)
     Zero DOM dependencies — public API preserved for tests & integrations.
     ========================================================================== */

  const DATA_URL = "data/promos.json";
  const STORAGE_KEY_PREFS = "radar-prefs-v1";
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

  const GALICIA_CARD_OPTIONS = [
    { id: "debit_visa", label: "Débito Visa" },
    { id: "debit_mastercard", label: "Débito Master" },
    { id: "credit_visa", label: "Crédito Visa" },
    { id: "credit_mastercard", label: "Crédito Master" },
    { id: "credit_amex", label: "Crédito Amex" },
  ];

  const VALID_GALICIA_CARD_IDS = new Set(GALICIA_CARD_OPTIONS.map((c) => c.id));

  const QUICK_CITIES = [
    { province: "CORRIENTES", city: "CORRIENTES", label: "Corrientes" },
    { province: "CHACO", city: "RESISTENCIA", label: "Resistencia" },
    { province: "CAPITAL FEDERAL", city: "CAPITAL FEDERAL", label: "CABA" },
    { province: "SANTA FE", city: "ROSARIO", label: "Rosario" },
    { province: "CORDOBA", city: "CORDOBA", label: "Córdoba" },
    { province: "MISIONES", city: "POSADAS", label: "Posadas" },
  ];

  // Must mirror BRAND_ALIAS_GROUPS in scraper/locations.py
  const BRAND_ALIAS_GROUPS = [
    ["changomas", "hiperchangomas", "superchangomas"],
    ["dia", "superdia", "supermercadosdia"],
    ["laanonima", "supermercadoslaanonima"],
    ["farmaplus", "farmaciasfarmaplus"],
    ["coto", "cotosupermercados"],
    ["jumbo", "supermercadosjumbo"],
    ["carrefour", "hipercarrefour", "carrefourmarket", "carrefourexpress"],
    ["disco", "supermercadosdisco"],
    ["vea", "supermercadosvea"],
    ["makro", "mayoristamakro"],
    ["fravega", "fravegamobile"],
    ["simmons", "simmonstandil"],
    ["farmacity", "farmacitylook"],
  ];

  const CANONICAL_BRAND_MAP = new Map();
  for (const group of BRAND_ALIAS_GROUPS) {
    const canonical = group[0];
    for (const alias of group) {
      CANONICAL_BRAND_MAP.set(alias, canonical);
    }
  }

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

  // Put "Todo" first in display order while preserving all category definitions
  const QUICK_CATEGORIES = [
    {
      id: "all",
      label: "Todo",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="5.5" height="5.5" rx="1.2"/><rect x="11.5" y="3" width="5.5" height="5.5" rx="1.2"/><rect x="3" y="11.5" width="5.5" height="5.5" rx="1.2"/><rect x="11.5" y="11.5" width="5.5" height="5.5" rx="1.2"/></svg>',
      categoryKeywords: [],
      merchantKeywords: [],
    },
    {
      id: "supermercados",
      label: "Supermercados",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4h2l2 9h8.5l2-6.5H6"/><circle cx="8.5" cy="16.5" r="1.2"/><circle cx="14.5" cy="16.5" r="1.2"/></svg>',
      categoryKeywords: ["supermercado", "almacen", "desayuno", "merienda", "lacteo", "fresco", "bebida", "limpieza"],
      merchantKeywords: ["coto", "jumbo", "dia", "changomas", "carrefour", "disco", "vea", "makro", "vital", "libertad", "josimar", "mayorista nini", "mercado municipal", "granja benedetti", "masgo", "la anonima"],
    },
    {
      id: "comida",
      label: "Comida y delivery",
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
      merchantKeywords: ["47 street", "showsport", "dexter", "sporting", "stock center", "adidas", "nike", "levis"],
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
  ];

  const CARREFOUR_PRICE_RE = /\(\s*(\$[\d.]+)\s+vs\s+(\$[\d.]+)\s*\)(?:\s*·\s*(.+))?/i;
  const DAY_RANGE_RE = /\b(domingo|lunes|martes|miercoles|jueves|viernes|sabado)\s+(?:a|al)\s+(domingo|lunes|martes|miercoles|jueves|viernes|sabado)\b/g;
  const DAY_SINGLE_RE = /\b(domingo|lunes|martes|miercoles|jueves|viernes|sabado)\b/g;
  const LOWER_TITLE_WORDS = new Set(["de", "del", "la", "las", "los", "y", "e", "en"]);

  function normalize(value) {
    return String(value || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  function normalizeBrand(name) {
    return normalize(name).replace(/[^a-z0-9]+/g, "");
  }

  function canonicalBrandKey(name) {
    const base = normalizeBrand(name);
    if (!base) return "";
    return CANONICAL_BRAND_MAP.get(base) || base;
  }

  function slugify(text) {
    return (
      normalize(text)
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+|-+$/g, "") || "unknown"
    );
  }

  function formatPlaceTitle(rawName) {
    const clean = String(rawName || "").trim();
    if (!clean) return "";
    if (clean.toUpperCase() === "CAPITAL FEDERAL") return "CABA";
    const words = clean.toLowerCase().split(/\s+/);
    return words
      .map((w, idx) => {
        if (idx > 0 && LOWER_TITLE_WORDS.has(w)) return w;
        return w.charAt(0).toUpperCase() + w.slice(1);
      })
      .join(" ");
  }

  // Collapse repeated adjacent house numbers such as "Avda Raul Alfonsin 3525 3525 3525"
  function cleanStreetAddress(rawAddress) {
    const text = String(rawAddress || "").trim().replace(/\s+/g, " ");
    if (!text) return "";
    const parts = text.split(" ");
    const out = [];
    for (const token of parts) {
      if (out.length > 0 && /^\d+$/.test(token) && out[out.length - 1] === token) {
        continue;
      }
      out.push(token);
    }
    return out.join(" ");
  }

  function parseValidWeekdays(rawDays) {
    if (!rawDays) return null;
    const text = normalize(rawDays).trim();
    if (!text || text.includes("todos los dias") || text === "todos") {
      return null;
    }

    const valid = new Set();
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

    DAY_SINGLE_RE.lastIndex = 0;
    while ((match = DAY_SINGLE_RE.exec(text)) !== null) {
      const idx = WEEKDAY_INDEX[match[1]];
      if (idx !== undefined) valid.add(idx);
    }

    return valid.size > 0 ? valid : null;
  }

  function resolveQuickCategory(promo) {
    const normCat = normalize(promo.category);
    const normMerchant = normalize(promo.merchant);
    const normTitle = normalize(promo.title);

    for (const def of QUICK_CATEGORIES) {
      if (def.id === "all") continue;
      if (normCat && def.categoryKeywords.some((kw) => normCat.includes(kw))) {
        return def.id;
      }
    }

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
    return {
      newPrice: match[1],
      oldPrice: match[2],
      teaser: match[3] ? match[3].trim() : null,
    };
  }

  function extractGaliciaNumericId(promoId) {
    if (!promoId) return null;
    const str = String(promoId);
    const raw = str.startsWith("galicia:") ? str.slice("galicia:".length) : str;
    return /^\d+$/.test(raw) ? Number(raw) : null;
  }

  function preparePromo(raw) {
    return {
      ...raw,
      _brandKey: canonicalBrandKey(raw.merchant),
      _numericId: raw.source === "galicia" ? extractGaliciaNumericId(raw.id) : null,
      _validWeekdays: parseValidWeekdays(raw.days),
      _quickCategory: resolveQuickCategory(raw),
      _prices: parseCarrefourPrices(raw),
      _searchText: normalize(
        [
          raw.merchant,
          raw.title,
          raw.benefit,
          raw.category,
          raw.days,
          raw.store,
          raw.zone,
          (raw.payment_methods || []).join(" "),
        ].join(" ")
      ),
    };
  }

  function deriveCarrefourZone(province, provinceToZoneMap, carrefourMeta) {
    const defaultZone = (carrefourMeta && carrefourMeta.default_zone) || "corrientes";
    const zonesMeta = (carrefourMeta && carrefourMeta.zones) || {};
    const provUpper = String(province || "").trim().toUpperCase();
    const mapped = provinceToZoneMap ? provinceToZoneMap[provUpper] : null;

    if (mapped && (!Object.keys(zonesMeta).length || zonesMeta[mapped])) {
      const zMeta = zonesMeta[mapped] || {};
      return {
        zoneId: mapped,
        label: zMeta.label || formatPlaceTitle(mapped),
        isFallback: false,
      };
    }

    const fallbackMeta = zonesMeta[defaultZone] || {};
    return {
      zoneId: defaultZone,
      label: fallbackMeta.label || formatPlaceTitle(defaultZone),
      isFallback: Boolean(provUpper),
    };
  }

  function buildCityContext(province, city, provinceData, cityDetailsData) {
    const brandMap = new Map();
    const promoStoresMap = new Map();

    const rawStores =
      (provinceData && provinceData.cities && provinceData.cities[city]) || [];

    for (const store of rawStores) {
      const bk = store.brand_key || canonicalBrandKey(store.brand);
      if (!bk) continue;
      if (!brandMap.has(bk)) {
        brandMap.set(bk, { count: 0, brandNames: new Set(), addresses: [] });
      }
      const entry = brandMap.get(bk);
      entry.count += 1;
      if (store.brand) entry.brandNames.add(store.brand);
    }

    const detailedStores = (cityDetailsData && cityDetailsData.stores) || [];
    for (const detail of detailedStores) {
      const bk = detail.brand_key || canonicalBrandKey(detail.brand);
      if (!bk) continue;
      if (!brandMap.has(bk)) {
        brandMap.set(bk, { count: 1, brandNames: new Set([detail.brand]), addresses: [] });
      }
      const entry = brandMap.get(bk);
      if (detail.address) {
        const addrObj = {
          storeId: detail.id,
          brand: detail.brand,
          address: detail.address,
          postalCode: detail.postal_code || null,
          promoIds: detail.promo_ids || [],
        };
        entry.addresses.push(addrObj);
        for (const pid of detail.promo_ids || []) {
          const numId = Number(pid);
          if (!promoStoresMap.has(numId)) {
            promoStoresMap.set(numId, []);
          }
          promoStoresMap.get(numId).push(addrObj);
        }
      }
    }

    return {
      province,
      city,
      hasDirectory: Boolean(provinceData),
      hasDetails: detailedStores.length > 0,
      totalStores: rawStores.length,
      brandMap,
      promoStoresMap,
    };
  }

  function matchesGaliciaCards(promo, selectedGaliciaCards) {
    if (promo.source !== "galicia") return true;
    if (!selectedGaliciaCards || selectedGaliciaCards.size === 0) return true;
    if (!promo.cards) return true;

    const accepted = [
      ...(promo.cards.debit || []),
      ...(promo.cards.credit || []),
    ];
    for (const cardId of selectedGaliciaCards) {
      if (accepted.includes(cardId)) return true;
    }
    return false;
  }

  function getGaliciaCardBadges(promo) {
    if (promo.source !== "galicia") return [];
    if (!promo.cards) {
      return [{ kind: "unknown", label: "Medios a confirmar" }];
    }
    const badges = [];
    const hasDebit = (promo.cards.debit || []).length > 0;
    const hasCredit = (promo.cards.credit || []).length > 0;
    if (hasDebit) {
      badges.push({ kind: "debit", label: "Débito ✓" });
    } else if (hasCredit) {
      badges.push({ kind: "credit-only", label: "Solo crédito" });
    }
    if (promo.cards.premium) {
      badges.push({ kind: "premium", label: "Solo clientes Eminent" });
    }
    return badges;
  }

  const PROMO_KINDS = [
    { id: "rebaja", label: "Rebajas" },
    { id: "llevas", label: "2x1 · 3x2 · 4x3" },
    { id: "segunda", label: "2da unidad" },
    { id: "tarjeta", label: "Bancos y tarjetas" },
  ];

  function promoKind(promo) {
    switch (promo.promo_type) {
      case "price_drop":
        return "rebaja";
      case "multibuy":
        return "llevas";
      case "second_unit":
        return "segunda";
      default:
        return "tarjeta";
    }
  }

  function effectivePct(promo) {
    return Number(promo.effective_pct ?? promo.discount_pct ?? 0) || 0;
  }

  // A promo is payable when it accepts any method the owner has, or any method at all.
  function canPay(promo, ownedMethods) {
    const methods = promo.payment_methods || [];
    if (!ownedMethods || ownedMethods.size === 0 || methods.length === 0) return true;
    return methods.some((m) => m === "Todos los medios" || ownedMethods.has(m));
  }

  function matchesScope(promo, scope, cityContext, derivedZone) {
    if (scope === "online") {
      return promo.source !== "carrefour" && Boolean(promo.is_online);
    }

    if (promo.source === "carrefour") {
      if (!promo.zone) return true;
      return promo.zone === derivedZone.zoneId;
    }

    if (!cityContext || !cityContext.hasDirectory) {
      return !promo.is_online;
    }

    if (promo.is_online) return false;

    if (promo.source === "galicia") {
      if (promo._numericId !== null && cityContext.promoStoresMap.has(promo._numericId)) {
        return true;
      }
      return Boolean(promo._brandKey && cityContext.brandMap.has(promo._brandKey));
    }

    if (promo.source === "modo") {
      return Boolean(promo._brandKey && cityContext.brandMap.has(promo._brandKey));
    }

    return false;
  }

  function getPromoLocationInfo(promo, scope, cityContext, derivedZone) {
    if (promo.source === "carrefour") {
      return {
        kind: "carrefour",
        label: promo.store || `Carrefour ${derivedZone.label}`,
        isFallbackZone: derivedZone.isFallback,
        zoneLabel: derivedZone.label,
      };
    }

    if (scope === "online" || promo.is_online) {
      return {
        kind: "online",
        label: "Online / todo el país",
      };
    }

    if (promo.source === "modo") {
      const entry = cityContext?.brandMap?.get(promo._brandKey);
      return {
        kind: "modo-inferred",
        storeCount: entry ? entry.count : 0,
        label: "Hay sucursal en tu ciudad (estimado)",
      };
    }

    if (promo.source === "galicia") {
      const exactAddresses =
        promo._numericId !== null
          ? cityContext?.promoStoresMap?.get(promo._numericId) || []
          : [];
      const brandEntry = cityContext?.brandMap?.get(promo._brandKey);
      const addresses =
        exactAddresses.length > 0
          ? exactAddresses
          : brandEntry?.addresses || [];
      const storeCount =
        exactAddresses.length > 0
          ? exactAddresses.length
          : brandEntry?.count || 0;

      return {
        kind: "galicia-city",
        storeCount,
        addresses,
        cityLabel: formatPlaceTitle(cityContext?.city || ""),
        provinceLabel: formatPlaceTitle(cityContext?.province || ""),
      };
    }

    return null;
  }

  function buildGoogleMapsUrl(brand, address, cityLabel, provinceLabel) {
    const query = [brand, address, cityLabel, provinceLabel, "Argentina"]
      .filter(Boolean)
      .join(", ");
    return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
  }

  function matchesFilters(promo, filters, cityContext, derivedZone, options = {}) {
    const { ignoreCategory = false, ignoreScope = false, ignoreKind = false } = options;

    if (!filters.eminent && promo.cards && promo.cards.premium) {
      return false;
    }

    if (filters.payableOnly && !canPay(promo, filters.ownedMethods)) {
      return false;
    }

    if (!ignoreKind && filters.kinds && filters.kinds.size > 0 && !filters.kinds.has(promoKind(promo))) {
      return false;
    }

    if (!ignoreScope && !matchesScope(promo, filters.scope, cityContext, derivedZone)) {
      return false;
    }

    if (filters.onlyToday && promo._validWeekdays !== null) {
      if (!promo._validWeekdays.has(filters.todayDay)) return false;
    }

    if (!matchesGaliciaCards(promo, filters.selectedGaliciaCards)) {
      return false;
    }

    if (!ignoreCategory && filters.category !== "all") {
      if (promo._quickCategory !== filters.category) return false;
    }

    if (filters.selectedSources.size > 0 && !filters.selectedSources.has(promo.source)) {
      return false;
    }

    if (filters.selectedPayments.size > 0) {
      const methods = promo.payment_methods || [];
      if (!methods.some((m) => filters.selectedPayments.has(m))) return false;
    }

    if (filters.minDiscount > 0 && effectivePct(promo) < filters.minDiscount) {
      return false;
    }

    if (filters.onlyNew && !promo.is_new) {
      return false;
    }

    if (filters.query.trim()) {
      const tokens = normalize(filters.query).trim().split(/\s+/).filter(Boolean);
      for (const token of tokens) {
        if (!promo._searchText.includes(token)) return false;
      }
    }

    return true;
  }

  function sortPromos(promos, sortBy) {
    const copy = promos.slice();
    copy.sort((a, b) => {
      if (sortBy === "expiring_soon") {
        const da = a.valid_until || "9999-12-31";
        const db = b.valid_until || "9999-12-31";
        if (da !== db) return da.localeCompare(db);
        return effectivePct(b) - effectivePct(a);
      }

      if (sortBy === "newest") {
        if (a.is_new !== b.is_new) return a.is_new ? -1 : 1;
        const fa = a.first_seen || "";
        const fb = b.first_seen || "";
        if (fb !== fa) return fb.localeCompare(fa);
        return effectivePct(b) - effectivePct(a);
      }

      const pa = effectivePct(a);
      const pb = effectivePct(b);
      if (pb !== pa) return pb - pa;
      const ia = a.installments || 0;
      const ib = b.installments || 0;
      if (ib !== ia) return ib - ia;
      return a.merchant.localeCompare(b.merchant, "es", { sensitivity: "base" });
    });
    return copy;
  }

  function computeHighlights(filteredPromos, limit = 6) {
    const candidates = filteredPromos
      .filter((p) => effectivePct(p) > 0)
      .slice()
      .sort((a, b) => {
        if (effectivePct(b) !== effectivePct(a)) {
          return effectivePct(b) - effectivePct(a);
        }
        return (b.installments || 0) - (a.installments || 0);
      });

    const selected = [];
    const merchantCounts = new Map();
    for (const promo of candidates) {
      const key = promo._brandKey || normalize(promo.merchant);
      const count = merchantCounts.get(key) || 0;
      if (count >= 2 && candidates.length > 10) continue;
      merchantCounts.set(key, count + 1);
      selected.push(promo);
      if (selected.length === limit) break;
    }
    return selected;
  }

  function formatRelativeTime(isoString) {
    if (!isoString) return "Sin datos de actualización";
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return "Actualizado hace poco";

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

  function getExpiryMeta(isoDate) {
    if (!isoDate) return null;
    const parts = isoDate.slice(0, 10).split("-");
    if (parts.length !== 3) return null;
    const target = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const remaining = Math.round((target - today) / 86400000);
    if (Number.isNaN(remaining)) return null;
    if (remaining <= 0) return { text: "Vence hoy", urgent: true };
    if (remaining === 1) return { text: "Vence mañana", urgent: true };
    if (remaining <= URGENT_EXPIRY_DAYS) {
      return { text: `Vence en ${remaining} días`, urgent: true };
    }
    return { text: `Hasta ${formatDateShort(isoDate)}`, urgent: false };
  }

  function findProvinceInIndex(placesIndex, rawProvince) {
    if (!placesIndex || !Array.isArray(placesIndex.provinces) || !rawProvince) return null;
    const targetSlug = slugify(rawProvince);
    const targetNorm = normalize(rawProvince).trim();
    return (
      placesIndex.provinces.find(
        (p) =>
          p.slug === targetSlug ||
          normalize(p.name).trim() === targetNorm
      ) || null
    );
  }

  function findCityInProvince(provinceEntry, rawCity) {
    if (!provinceEntry || !Array.isArray(provinceEntry.cities) || !rawCity) return null;
    const targetSlug = slugify(rawCity);
    const targetNorm = normalize(rawCity).trim();
    return (
      provinceEntry.cities.find(
        (c) =>
          slugify(c.name) === targetSlug ||
          normalize(c.name).trim() === targetNorm
      ) || null
    );
  }

  function loadStoredPrefs() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY_PREFS);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch (_) {
      return {};
    }
  }

  function saveStoredPrefs(prefs) {
    try {
      localStorage.setItem(STORAGE_KEY_PREFS, JSON.stringify(prefs));
    } catch (_) {
      // Ignore storage restrictions
    }
  }

  function setsEqual(a, b) {
    if (a.size !== b.size) return false;
    for (const item of a) {
      if (!b.has(item)) return false;
    }
    return true;
  }

  window.RadarEngine = {
    SOURCE_LABELS,
    PAYMENT_PRIORITY,
    GALICIA_CARD_OPTIONS,
    QUICK_CATEGORIES,
    QUICK_CITIES,
    WEEKDAYS_ES,
    normalize,
    normalizeBrand,
    canonicalBrandKey,
    slugify,
    formatPlaceTitle,
    cleanStreetAddress,
    parseValidWeekdays,
    resolveQuickCategory,
    parseCarrefourPrices,
    preparePromo,
    deriveCarrefourZone,
    buildCityContext,
    matchesGaliciaCards,
    getGaliciaCardBadges,
    PROMO_KINDS,
    promoKind,
    effectivePct,
    canPay,
    matchesScope,
    getPromoLocationInfo,
    buildGoogleMapsUrl,
    matchesFilters,
    sortPromos,
    computeHighlights,
    formatRelativeTime,
    formatExactTimestamp,
    getExpiryMeta,
    findProvinceInIndex,
    findCityInProvince,
  };

})();
