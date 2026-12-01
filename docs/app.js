(() => {
  "use strict";

  /* ==========================================================================
     PART 1: PURE DATA, LOCATION, CARD & FILTER LOGIC (RadarEngine)
     Zero DOM dependencies — safe to reuse across UI redesigns.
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

  const QUICK_CATEGORIES = [
    {
      id: "supermercados",
      label: "Supermercados",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4h2l2 9h8.5l2-6.5H6"/><circle cx="8.5" cy="16.5" r="1.2"/><circle cx="14.5" cy="16.5" r="1.2"/></svg>',
      categoryKeywords: ["supermercado", "almacen", "desayuno", "merienda", "lacteo", "fresco", "bebida", "limpieza"],
      merchantKeywords: ["coto", "jumbo", "dia", "changomas", "carrefour", "disco", "vea", "makro", "vital", "libertad", "josimar", "mayorista nini", "mercado municipal", "granja benedetti", "masgo", "la anonima"],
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
    {
      id: "all",
      label: "Todo",
      icon: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="5.5" height="5.5" rx="1.2"/><rect x="11.5" y="3" width="5.5" height="5.5" rx="1.2"/><rect x="3" y="11.5" width="5.5" height="5.5" rx="1.2"/><rect x="11.5" y="11.5" width="5.5" height="5.5" rx="1.2"/></svg>',
      categoryKeywords: [],
      merchantKeywords: [],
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
    return normalize(text)
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "unknown";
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
    // Unknown cards stay visible with "Medios a confirmar" note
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
      badges.push({ kind: "premium", label: "Solo Black/Eminent" });
    }
    return badges;
  }

  function matchesScope(promo, scope, cityContext, derivedZone) {
    if (scope === "online") {
      return promo.source !== "carrefour" && Boolean(promo.is_online);
    }

    // scope === "city" ("En tu ciudad")
    if (promo.source === "carrefour") {
      if (!promo.zone) return true;
      return promo.zone === derivedZone.zoneId;
    }

    // If places directory hasn't loaded, gracefully show non-online promos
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
    const { ignoreCategory = false, ignoreScope = false } = options;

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

    if (filters.minDiscount > 0 && Number(promo.discount_pct || 0) < filters.minDiscount) {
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
        return (b.discount_pct || 0) - (a.discount_pct || 0);
      }

      if (sortBy === "newest") {
        if (a.is_new !== b.is_new) return a.is_new ? -1 : 1;
        const fa = a.first_seen || "";
        const fb = b.first_seen || "";
        if (fb !== fa) return fb.localeCompare(fa);
        return (b.discount_pct || 0) - (a.discount_pct || 0);
      }

      const pa = a.discount_pct || 0;
      const pb = b.discount_pct || 0;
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
      .filter((p) => Number(p.discount_pct || 0) > 0)
      .slice()
      .sort((a, b) => {
        if ((b.discount_pct || 0) !== (a.discount_pct || 0)) {
          return (b.discount_pct || 0) - (a.discount_pct || 0);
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
      // Ignore storage quota or private-mode restrictions
    }
  }

  function setsEqual(a, b) {
    if (a.size !== b.size) return false;
    for (const item of a) {
      if (!b.has(item)) return false;
    }
    return true;
  }

  // Expose pure logic layer for reuse / automated checks / future UI redesign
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
    parseValidWeekdays,
    resolveQuickCategory,
    parseCarrefourPrices,
    preparePromo,
    deriveCarrefourZone,
    buildCityContext,
    matchesGaliciaCards,
    getGaliciaCardBadges,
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

  /* ==========================================================================
     PART 2: STATE, LAZY PLACE LOADERS & DOM RENDERING
     ========================================================================== */

  const state = {
    promos: [],
    filteredPromos: [],
    sourcesMeta: {},
    locationMeta: {},
    profileDefaults: {
      galiciaCards: ["debit_visa"],
    },
    generatedAt: null,
    todayDay: new Date().getDay(),

    // Places directory & lazy caches
    placesIndex: null,
    provinceCache: new Map(), // slug -> province JSON
    cityDetailsCache: new Map(), // detail_slug -> city details JSON
    cityContext: null,
    derivedZone: { zoneId: "corrientes", label: "Corrientes", isFallback: false },

    // Location & Scope
    province: "CORRIENTES",
    city: "CORRIENTES",
    scope: "city", // "city" | "online"

    // Filters
    query: "",
    onlyToday: true,
    category: "all",
    selectedPayments: new Set(),
    selectedSources: new Set(),
    selectedGaliciaCards: new Set(["debit_visa"]),
    galiciaCardsOverridden: false,
    minDiscount: 0,
    onlyNew: false,
    sortBy: "discount_desc",

    // UI state
    renderedCount: 0,
    sheetOpen: false,
    popoverOpen: false,
    locationModalOpen: false,
    modalProvince: "CORRIENTES",
    modalCityQuery: "",
  };

  const els = {
    lastUpdated: document.getElementById("last-updated"),
    locationBtn: document.getElementById("location-btn"),
    locationBtnLabel: document.getElementById("location-btn-label"),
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

    scopeCityBtn: document.getElementById("scope-city-btn"),
    scopeCityLabel: document.getElementById("scope-city-label"),
    scopeCityCount: document.getElementById("scope-city-count"),
    scopeOnlineBtn: document.getElementById("scope-online-btn"),
    scopeOnlineCount: document.getElementById("scope-online-count"),
    zoneFallbackNote: document.getElementById("zone-fallback-note"),

    sheetBackdrop: document.getElementById("sheet-backdrop"),
    filterPanel: document.getElementById("filter-panel"),
    panelClearBtn: document.getElementById("panel-clear-btn"),
    sheetCloseBtn: document.getElementById("sheet-close-btn"),
    sheetApplyBtn: document.getElementById("sheet-apply-btn"),
    mobileFilterFab: document.getElementById("mobile-filter-fab"),
    fabLabel: document.getElementById("fab-label"),

    galiciaCardChips: document.getElementById("galicia-card-chips"),
    gcardAllBtn: document.getElementById("gcard-all-btn"),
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
    emptySwitchOnline: document.getElementById("empty-switch-online"),
    emptyDisableToday: document.getElementById("empty-disable-today"),
    emptyClearAll: document.getElementById("empty-clear-all"),

    listSection: document.getElementById("list-section"),
    grid: document.getElementById("promos-grid"),
    scrollSentinel: document.getElementById("scroll-sentinel"),
    loadMoreWrap: document.getElementById("load-more-wrap"),
    loadMoreBtn: document.getElementById("load-more-btn"),

    locationBackdrop: document.getElementById("location-backdrop"),
    locationModal: document.getElementById("location-modal"),
    locationCloseBtn: document.getElementById("location-close-btn"),
    locQuickCities: document.getElementById("loc-quick-cities"),
    locProvinceSelect: document.getElementById("loc-province-select"),
    locCitySearch: document.getElementById("loc-city-search"),
    locCarrefourHint: document.getElementById("loc-carrefour-hint"),
    locCityList: document.getElementById("loc-city-list"),
  };

  let observer = null;
  const urlOverrides = {
    province: null,
    city: null,
    scope: null,
    gcard: null,
  };

  /* --------------------------------------------------------------------------
     URL & LocalStorage Persistence
     -------------------------------------------------------------------------- */
  function readInitialParams() {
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

      const prov = params.get("prov");
      if (prov) urlOverrides.province = prov;

      const ciudad = params.get("ciudad");
      if (ciudad) urlOverrides.city = ciudad;

      const scope = params.get("scope");
      if (scope === "city" || scope === "online") {
        urlOverrides.scope = scope;
        state.scope = scope;
      }

      const gcard = params.get("gcard");
      if (gcard !== null) {
        urlOverrides.gcard = gcard;
      }
    } catch (_) {
      // Ignore malformed query string
    }
  }

  function applyProfileAndStoredDefaults() {
    const stored = loadStoredPrefs();
    const defaultProv = state.locationMeta.default_province || "CORRIENTES";
    const defaultCity = state.locationMeta.default_city || "CORRIENTES";

    state.province = urlOverrides.province || stored.province || defaultProv;
    state.city = urlOverrides.city || stored.city || defaultCity;
    if (!urlOverrides.scope && (stored.scope === "city" || stored.scope === "online")) {
      state.scope = stored.scope;
    }

    const profileDefaultCards = Array.isArray(state.profileDefaults.galiciaCards)
      ? state.profileDefaults.galiciaCards.filter((c) => VALID_GALICIA_CARD_IDS.has(c))
      : ["debit_visa"];

    if (urlOverrides.gcard !== null) {
      state.galiciaCardsOverridden = true;
      if (urlOverrides.gcard === "all" || urlOverrides.gcard === "") {
        state.selectedGaliciaCards = new Set();
      } else {
        const parsed = urlOverrides.gcard
          .split(",")
          .map((s) => s.trim())
          .filter((c) => VALID_GALICIA_CARD_IDS.has(c));
        state.selectedGaliciaCards = new Set(parsed);
      }
    } else if (Array.isArray(stored.galiciaCards)) {
      state.galiciaCardsOverridden = true;
      state.selectedGaliciaCards = new Set(
        stored.galiciaCards.filter((c) => VALID_GALICIA_CARD_IDS.has(c))
      );
    } else {
      state.selectedGaliciaCards = new Set(profileDefaultCards);
    }
  }

  function persistPrefs() {
    saveStoredPrefs({
      province: state.province,
      city: state.city,
      scope: state.scope,
      galiciaCards: Array.from(state.selectedGaliciaCards),
    });
  }

  function syncUrlFromState() {
    try {
      const params = new URLSearchParams();
      const defaultProv = state.locationMeta.default_province || "CORRIENTES";
      const defaultCity = state.locationMeta.default_city || "CORRIENTES";

      if (state.province !== defaultProv || state.city !== defaultCity) {
        params.set("prov", slugify(state.province));
        params.set("ciudad", slugify(state.city));
      }
      if (state.scope !== "city") {
        params.set("scope", state.scope);
      }

      const defaultCardSet = new Set(state.profileDefaults.galiciaCards || []);
      if (!setsEqual(state.selectedGaliciaCards, defaultCardSet)) {
        params.set(
          "gcard",
          state.selectedGaliciaCards.size === 0
            ? "all"
            : Array.from(state.selectedGaliciaCards).join(",")
        );
      }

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
     Lazy Places Data Loaders (data/places/index.json, <province>.json, details)
     -------------------------------------------------------------------------- */
  async function loadPlacesIndex() {
    const indexPath = state.locationMeta.places_index || "data/places/index.json";
    try {
      const resp = await fetch(`${indexPath}?t=${Date.now()}`, { cache: "no-cache" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.placesIndex = await resp.json();
    } catch (_) {
      state.placesIndex = null;
    }
  }

  async function loadProvinceData(slug) {
    if (!slug) return null;
    if (state.provinceCache.has(slug)) {
      return state.provinceCache.get(slug);
    }
    try {
      const resp = await fetch(`data/places/${slug}.json`, { cache: "no-cache" });
      if (!resp.ok) return null;
      const data = await resp.json();
      state.provinceCache.set(slug, data);
      return data;
    } catch (_) {
      return null;
    }
  }

  async function loadCityDetails(detailSlug) {
    if (!detailSlug) return null;
    if (state.cityDetailsCache.has(detailSlug)) {
      return state.cityDetailsCache.get(detailSlug);
    }
    try {
      const resp = await fetch(`data/places/details/${detailSlug}.json`, { cache: "no-cache" });
      if (!resp.ok) return null;
      const data = await resp.json();
      state.cityDetailsCache.set(detailSlug, data);
      return data;
    } catch (_) {
      return null;
    }
  }

  async function activateLocation(rawProvince, rawCity, { persist = true } = {}) {
    let provName = String(rawProvince || "CORRIENTES").trim().toUpperCase();
    let cityName = String(rawCity || "CORRIENTES").trim().toUpperCase();
    let provinceData = null;
    let cityDetailsData = null;

    if (state.placesIndex) {
      let provEntry = findProvinceInIndex(state.placesIndex, provName);
      if (!provEntry) {
        provEntry =
          findProvinceInIndex(
            state.placesIndex,
            state.locationMeta.default_province || "CORRIENTES"
          ) || state.placesIndex.provinces[0];
      }
      if (provEntry) {
        provName = provEntry.name;
        let cityEntry = findCityInProvince(provEntry, cityName);
        if (!cityEntry) {
          // Pick the city with most stores in that province
          cityEntry = provEntry.cities
            .slice()
            .sort((a, b) => (b.store_count || 0) - (a.store_count || 0))[0];
        }
        if (cityEntry) {
          cityName = cityEntry.name;
          const [pData, dData] = await Promise.all([
            loadProvinceData(provEntry.slug),
            cityEntry.detail_slug ? loadCityDetails(cityEntry.detail_slug) : Promise.resolve(null),
          ]);
          provinceData = pData;
          cityDetailsData = dData;
        }
      }
    }

    state.province = provName;
    state.city = cityName;
    state.modalProvince = provName;
    state.cityContext = buildCityContext(provName, cityName, provinceData, cityDetailsData);
    state.derivedZone = deriveCarrefourZone(
      provName,
      state.locationMeta.province_to_carrefour_zone ||
        state.placesIndex?.province_to_carrefour_zone ||
        {},
      state.sourcesMeta.carrefour
    );

    if (persist) {
      persistPrefs();
    }
    onFiltersChanged();
  }

  /* --------------------------------------------------------------------------
     Theme, Popover, Sheet & Location Modal Controls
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

  function setLocationModalOpen(open) {
    state.locationModalOpen = open;
    els.locationModal.hidden = !open;
    els.locationBackdrop.hidden = !open;
    document.body.classList.toggle("modal-open", open);
    els.locationBtn.setAttribute("aria-expanded", String(open));
    if (open) {
      state.modalProvince = state.province;
      state.modalCityQuery = "";
      els.locCitySearch.value = "";
      renderLocationModal();
      els.locCitySearch.focus();
    } else {
      els.locationBtn.focus();
    }
  }

  /* --------------------------------------------------------------------------
     Rendering: Location Selector & Modal
     -------------------------------------------------------------------------- */
  function renderLocationHeader() {
    const cityLabel = formatPlaceTitle(state.city);
    els.locationBtnLabel.textContent = cityLabel;
    els.locationBtn.title = `${cityLabel}, ${formatPlaceTitle(state.province)}`;
    els.scopeCityLabel.textContent = `En ${cityLabel}`;
  }

  function renderLocationModal() {
    // Quick-pick cities
    els.locQuickCities.innerHTML = "";
    for (const qc of QUICK_CITIES) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "f-chip";
      const isCurrent =
        state.province === qc.province && state.city === qc.city;
      btn.setAttribute("aria-pressed", String(isCurrent));
      btn.textContent = qc.label;
      btn.addEventListener("click", async () => {
        setLocationModalOpen(false);
        await activateLocation(qc.province, qc.city);
      });
      els.locQuickCities.appendChild(btn);
    }

    // Province dropdown
    const provinces = state.placesIndex?.provinces || [];
    els.locProvinceSelect.innerHTML = "";
    for (const prov of provinces) {
      const opt = document.createElement("option");
      opt.value = prov.name;
      opt.textContent = `${formatPlaceTitle(prov.name)} (${prov.store_count.toLocaleString("es-AR")} locales)`;
      if (prov.name === state.modalProvince) opt.selected = true;
      els.locProvinceSelect.appendChild(opt);
    }

    // Carrefour zone hint for selected modal province
    const zonePreview = deriveCarrefourZone(
      state.modalProvince,
      state.locationMeta.province_to_carrefour_zone ||
        state.placesIndex?.province_to_carrefour_zone ||
        {},
      state.sourcesMeta.carrefour
    );
    els.locCarrefourHint.textContent = zonePreview.isFallback
      ? `Precios Carrefour: ${zonePreview.label} (zona de referencia)`
      : `Precios Carrefour: zona ${zonePreview.label}`;

    renderModalCityList();
  }

  function renderModalCityList() {
    els.locCityList.innerHTML = "";
    const provEntry = findProvinceInIndex(state.placesIndex, state.modalProvince);
    if (!provEntry) return;

    const q = normalize(state.modalCityQuery).trim();
    const cities = provEntry.cities
      .filter((c) => !q || normalize(c.name).includes(q))
      .slice()
      .sort((a, b) => {
        if (b.store_count !== a.store_count) return b.store_count - a.store_count;
        return a.name.localeCompare(b.name, "es");
      });

    if (cities.length === 0) {
      const li = document.createElement("li");
      li.className = "filter-helper";
      li.textContent = "No encontramos esa localidad en esta provincia.";
      els.locCityList.appendChild(li);
      return;
    }

    const fragment = document.createDocumentFragment();
    for (const cityObj of cities.slice(0, 80)) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "loc-city-btn";
      btn.setAttribute("role", "option");
      const isSelected =
        state.province === provEntry.name && state.city === cityObj.name;
      btn.setAttribute("aria-selected", String(isSelected));

      const nameSpan = document.createElement("span");
      nameSpan.textContent = formatPlaceTitle(cityObj.name);

      const metaSpan = document.createElement("span");
      metaSpan.className = "loc-city-meta tabular";
      if (cityObj.detail_slug) {
        const badge = document.createElement("span");
        badge.className = "loc-city-badge";
        badge.textContent = "Direcciones";
        metaSpan.appendChild(badge);
      }
      const countText = document.createElement("span");
      countText.textContent = `${cityObj.store_count} ${cityObj.store_count === 1 ? "local" : "locales"}`;
      metaSpan.appendChild(countText);

      btn.append(nameSpan, metaSpan);
      btn.addEventListener("click", async () => {
        setLocationModalOpen(false);
        await activateLocation(provEntry.name, cityObj.name);
      });
      li.appendChild(btn);
      fragment.appendChild(li);
    }
    els.locCityList.appendChild(fragment);
  }

  /* --------------------------------------------------------------------------
     Rendering: Header Health, Scope Tabs, Categories, Filters, Active Chips
     -------------------------------------------------------------------------- */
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

  function getGaliciaCardLabel(cardId) {
    const found = GALICIA_CARD_OPTIONS.find((c) => c.id === cardId);
    return found ? found.label : cardId;
  }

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

      const left = document.createElement("span");
      left.className = "health-row-left";
      const rowDot = document.createElement("span");
      rowDot.className = `h-dot ${isOk ? "h-dot--ok" : "h-dot--error"}`;
      const nameEl = document.createElement("span");
      nameEl.textContent = label;
      left.append(rowDot, nameEl);

      const meta = document.createElement("span");
      meta.className = "health-row-meta tabular";
      if (!isOk) {
        meta.textContent = "Error al actualizar";
      } else if (key === "carrefour" && info.zones) {
        const zoneCount = Object.keys(info.zones).length;
        meta.textContent = `${count.toLocaleString("es-AR")} · ${zoneCount} zonas`;
      } else if (key === "galicia" && typeof info.cards_enriched === "number") {
        meta.textContent = `${count.toLocaleString("es-AR")} (${info.cards_enriched} c/tarjetas)`;
      } else {
        meta.textContent = `${count.toLocaleString("es-AR")} promos`;
      }

      if (!isOk && info?.error) {
        row.title = info.error;
      }
      row.append(left, meta);
      els.healthList.appendChild(row);
    }

    const placesMeta = state.locationMeta?.places;
    if (placesMeta) {
      const isOk = placesMeta.status === "ok";
      const row = document.createElement("li");
      row.className = `health-row ${isOk ? "" : "health-row--error"}`;
      const left = document.createElement("span");
      left.className = "health-row-left";
      const dot = document.createElement("span");
      dot.className = `h-dot ${isOk ? "h-dot--ok" : "h-dot--error"}`;
      const nameEl = document.createElement("span");
      nameEl.textContent = "Locales";
      left.append(dot, nameEl);

      const meta = document.createElement("span");
      meta.className = "health-row-meta tabular";
      meta.textContent = isOk
        ? `${Number(placesMeta.stores || 0).toLocaleString("es-AR")} sucursales`
        : "Error";
      row.append(left, meta);
      els.healthList.appendChild(row);
    }
  }

  function renderScopeBar() {
    let cityCount = 0;
    let onlineCount = 0;
    for (const promo of state.promos) {
      if (!matchesFilters(promo, state, state.cityContext, state.derivedZone, { ignoreScope: true })) {
        continue;
      }
      if (matchesScope(promo, "city", state.cityContext, state.derivedZone)) {
        cityCount += 1;
      }
      if (matchesScope(promo, "online", state.cityContext, state.derivedZone)) {
        onlineCount += 1;
      }
    }

    els.scopeCityBtn.setAttribute("aria-selected", String(state.scope === "city"));
    els.scopeOnlineBtn.setAttribute("aria-selected", String(state.scope === "online"));
    els.scopeCityCount.textContent = cityCount.toLocaleString("es-AR");
    els.scopeOnlineCount.textContent = onlineCount.toLocaleString("es-AR");

    const showFallback =
      state.scope === "city" &&
      state.derivedZone.isFallback &&
      (state.selectedSources.size === 0 || state.selectedSources.has("carrefour"));
    if (showFallback) {
      els.zoneFallbackNote.textContent = `Precios de Carrefour de ${state.derivedZone.label} (sin sucursal mapeada en ${formatPlaceTitle(state.province)}).`;
      els.zoneFallbackNote.hidden = false;
    } else {
      els.zoneFallbackNote.hidden = true;
    }
  }

  function renderCategoryChips() {
    const counts = new Map();
    let total = 0;
    for (const promo of state.promos) {
      if (!matchesFilters(promo, state, state.cityContext, state.derivedZone, { ignoreCategory: true })) {
        continue;
      }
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
      btn.innerHTML = `<span class="cat-chip-icon" aria-hidden="true">${cat.icon}</span>`;

      const labelSpan = document.createElement("span");
      labelSpan.textContent = cat.label;
      const countSpan = document.createElement("span");
      countSpan.className = "cat-chip-count";
      countSpan.textContent = String(count);

      btn.append(labelSpan, countSpan);
      btn.addEventListener("click", () => {
        state.category = cat.id;
        onFiltersChanged();
      });
      els.categoryChips.appendChild(btn);
    }
  }

  function renderFilterPanelControls() {
    if (document.activeElement !== els.searchInput) {
      els.searchInput.value = state.query;
    }
    els.searchClear.hidden = state.query.length === 0;
    els.todayToggle.checked = state.onlyToday;
    els.sortSelect.value = state.sortBy;
    els.minDiscount.value = String(state.minDiscount);
    els.minDiscountValue.textContent = state.minDiscount === 0 ? "Todos" : `≥ ${state.minDiscount}%`;
    els.onlyNewToggle.checked = state.onlyNew;

    // Galicia debit/credit card selector
    els.galiciaCardChips.innerHTML = "";
    const isAllCards = state.selectedGaliciaCards.size === 0;
    els.gcardAllBtn.textContent = isAllCards ? "Todas ✓" : "Todas";
    for (const opt of GALICIA_CARD_OPTIONS) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "f-chip";
      const pressed = state.selectedGaliciaCards.has(opt.id);
      btn.setAttribute("aria-pressed", String(pressed));
      btn.textContent = opt.label;
      btn.addEventListener("click", () => {
        if (state.selectedGaliciaCards.has(opt.id)) {
          state.selectedGaliciaCards.delete(opt.id);
        } else {
          state.selectedGaliciaCards.add(opt.id);
        }
        state.galiciaCardsOverridden = true;
        persistPrefs();
        onFiltersChanged();
      });
      els.galiciaCardChips.appendChild(btn);
    }

    // Payment chips (scoped to current city/online + today + Galicia cards)
    const payCounts = new Map();
    const sourceCounts = new Map();
    for (const promo of state.promos) {
      if (!matchesScope(promo, state.scope, state.cityContext, state.derivedZone)) continue;
      if (state.onlyToday && promo._validWeekdays !== null && !promo._validWeekdays.has(state.todayDay)) {
        continue;
      }
      if (!matchesGaliciaCards(promo, state.selectedGaliciaCards)) continue;

      sourceCounts.set(promo.source, (sourceCounts.get(promo.source) || 0) + 1);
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
      const labelEl = document.createElement("span");
      labelEl.textContent = method;
      const countEl = document.createElement("span");
      countEl.className = "f-chip-count";
      countEl.textContent = String(payCounts.get(method) || 0);
      btn.append(labelEl, countEl);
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
      const labelEl = document.createElement("span");
      labelEl.textContent = SOURCE_LABELS[source] || source;
      const countEl = document.createElement("span");
      countEl.className = "f-chip-count";
      countEl.textContent = String(sourceCounts.get(source) || 0);
      btn.append(labelEl, countEl);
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

    const advCount = countAdvancedFilters();
    els.fabLabel.textContent = advCount > 0 ? `Filtros (${advCount})` : "Filtros";
    els.panelClearBtn.hidden = advCount === 0;
  }

  function renderActiveFilterChips() {
    const chips = [];

    if (state.selectedGaliciaCards.size > 0) {
      const labels = Array.from(state.selectedGaliciaCards).map(getGaliciaCardLabel).join(" + ");
      chips.push({
        label: `Galicia: ${labels}`,
        ariaLabel: "Mostrar todas las tarjetas Galicia",
        remove: () => {
          state.selectedGaliciaCards.clear();
          state.galiciaCardsOverridden = true;
          persistPrefs();
          onFiltersChanged();
        },
      });
    }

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
        btn.setAttribute("aria-label", chip.ariaLabel || `Quitar filtro ${chip.label}`);
        const textSpan = document.createElement("span");
        textSpan.textContent = chip.label;
        const closeSpan = document.createElement("span");
        closeSpan.setAttribute("aria-hidden", "true");
        closeSpan.textContent = "×";
        btn.append(textSpan, closeSpan);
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
    const topSix = computeHighlights(state.filteredPromos, 6);

    if (topSix.length < 2 || (state.query.trim() && state.filteredPromos.length <= 6)) {
      els.highlightsSection.hidden = true;
      return;
    }

    const weekdayName = WEEKDAYS_ES[state.todayDay];
    const cityLabel = formatPlaceTitle(state.city);
    const whereSuffix = state.scope === "city" ? ` en ${cityLabel}` : " online";
    const catSuffix = state.category !== "all" ? ` · ${getCategoryLabel(state.category)}` : "";

    els.highlightsHeading.textContent = state.onlyToday
      ? `Lo mejor de hoy${whereSuffix}${catSuffix}`
      : `Mayores descuentos${whereSuffix}${catSuffix}`;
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
      const locInfo = getPromoLocationInfo(promo, state.scope, state.cityContext, state.derivedZone);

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
        const newEl = document.createElement("span");
        newEl.className = "price-new";
        newEl.textContent = prices.newPrice;
        const oldEl = document.createElement("span");
        oldEl.className = "price-old";
        oldEl.textContent = prices.oldPrice;
        priceRow.append(newEl, oldEl);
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

      const footer = document.createElement("div");
      footer.className = "hero-footer";

      const meta = document.createElement("span");
      if (isCarrefour && locInfo?.label) {
        meta.textContent = locInfo.label;
      } else if (locInfo?.kind === "galicia-city" && locInfo.storeCount > 0) {
        meta.textContent =
          locInfo.storeCount === 1
            ? `1 local en ${locInfo.cityLabel}`
            : `${locInfo.storeCount} locales en ${locInfo.cityLabel}`;
      } else if (expiry) {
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
     Rendering: Compact Main Promo Cards + Addresses + Card Badges
     -------------------------------------------------------------------------- */
  function renderAddressBlock(promo, locInfo) {
    if (!locInfo || locInfo.kind !== "galicia-city" || !locInfo.addresses.length) {
      return null;
    }

    const wrap = document.createElement("div");
    wrap.className = "card-addresses";

    if (locInfo.addresses.length === 1) {
      const addr = locInfo.addresses[0];
      const line = document.createElement("div");
      line.className = "address-inline";

      const text = document.createElement("span");
      text.textContent = `📍 ${addr.address}`;
      const mapLink = document.createElement("a");
      mapLink.className = "maps-link";
      mapLink.href = buildGoogleMapsUrl(
        addr.brand || promo.merchant,
        addr.address,
        locInfo.cityLabel,
        locInfo.provinceLabel
      );
      mapLink.target = "_blank";
      mapLink.rel = "noopener noreferrer";
      mapLink.textContent = "Mapa ↗";

      line.append(text, mapLink);
      wrap.appendChild(line);
      return wrap;
    }

    const details = document.createElement("details");
    details.className = "address-details";
    const summary = document.createElement("summary");
    summary.textContent = `Ver direcciones (${locInfo.addresses.length})`;
    details.appendChild(summary);

    const ul = document.createElement("ul");
    ul.className = "address-list";
    for (const addr of locInfo.addresses) {
      const li = document.createElement("li");
      const text = document.createElement("span");
      text.textContent = addr.address;
      const mapLink = document.createElement("a");
      mapLink.className = "maps-link";
      mapLink.href = buildGoogleMapsUrl(
        addr.brand || promo.merchant,
        addr.address,
        locInfo.cityLabel,
        locInfo.provinceLabel
      );
      mapLink.target = "_blank";
      mapLink.rel = "noopener noreferrer";
      mapLink.textContent = "Mapa ↗";
      li.append(text, mapLink);
      ul.appendChild(li);
    }
    details.appendChild(ul);
    wrap.appendChild(details);
    return wrap;
  }

  function createPromoCard(promo) {
    const card = document.createElement("article");
    card.className = "promo-card";

    const isCarrefour = promo.source === "carrefour";
    const prices = promo._prices;
    const expiry = getExpiryMeta(promo.valid_until);
    const locInfo = getPromoLocationInfo(promo, state.scope, state.cityContext, state.derivedZone);

    const row = document.createElement("div");
    row.className = "card-row";

    if (isCarrefour && promo.image) {
      const thumbWrap = document.createElement("div");
      thumbWrap.className = "product-thumb-wrap";

      const img = document.createElement("img");
      img.className = "product-thumb";
      img.src = promo.image;
      img.alt = promo.title;
      img.loading = "lazy";
      img.decoding = "async";
      img.addEventListener("error", () => img.remove());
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
      const newEl = document.createElement("span");
      newEl.className = "price-new";
      newEl.textContent = prices.newPrice;
      const oldEl = document.createElement("span");
      oldEl.className = "price-old";
      oldEl.textContent = prices.oldPrice;
      priceRow.append(newEl, oldEl);
      if (prices.teaser) {
        const teaserEl = document.createElement("span");
        teaserEl.className = "price-teaser";
        teaserEl.textContent = prices.teaser;
        priceRow.appendChild(teaserEl);
      }
      content.appendChild(priceRow);
    } else if (promo.benefit) {
      const benefitEl = document.createElement("p");
      benefitEl.className = "card-benefit";
      benefitEl.textContent = promo.benefit;
      content.appendChild(benefitEl);
    }

    // Location + Days + Expiry meta row
    const metaRow = document.createElement("div");
    metaRow.className = "card-meta-row";

    if (locInfo) {
      if (locInfo.kind === "carrefour") {
        const storeEl = document.createElement("span");
        storeEl.className = "meta-pill meta-pill--store";
        storeEl.textContent = `📍 ${locInfo.label}`;
        metaRow.appendChild(storeEl);
      } else if (locInfo.kind === "galicia-city" && locInfo.storeCount > 0) {
        const countEl = document.createElement("span");
        countEl.className = "meta-pill meta-pill--store";
        countEl.textContent =
          locInfo.storeCount === 1
            ? `1 local en ${locInfo.cityLabel}`
            : `${locInfo.storeCount} locales en ${locInfo.cityLabel}`;
        metaRow.appendChild(countEl);
      } else if (locInfo.kind === "modo-inferred") {
        const hintEl = document.createElement("span");
        hintEl.className = "meta-pill meta-pill--inferred";
        hintEl.textContent = locInfo.label;
        metaRow.appendChild(hintEl);
      }
    }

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
      expEl.className = expiry.urgent
        ? "meta-pill meta-pill--urgent tabular"
        : "meta-pill tabular";
      expEl.textContent = expiry.text;
      metaRow.appendChild(expEl);
    }

    if (metaRow.childElementCount > 0) {
      content.appendChild(metaRow);
    }

    const addressBlock = renderAddressBlock(promo, locInfo);
    if (addressBlock) {
      content.appendChild(addressBlock);
    }

    row.appendChild(content);

    // Bottom bar: source/payment badges + Galicia debit/credit/premium badges + CTA link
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

    const methods = (promo.payment_methods || []).slice(0, 3);
    for (const method of methods) {
      // Avoid noisy generic "Débito" badge when we render exact Galicia card badge
      if (promo.source === "galicia" && normalize(method) === "debito") continue;
      const tag = document.createElement("span");
      tag.className = paymentBadgeClass(method);
      tag.textContent = method;
      payWrap.appendChild(tag);
    }

    for (const cBadge of getGaliciaCardBadges(promo)) {
      const tag = document.createElement("span");
      tag.className = `pay-badge pay-badge--${cBadge.kind}`;
      tag.textContent = cBadge.label;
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
    const weekdayName = WEEKDAYS_ES[state.todayDay];
    const cityLabel = formatPlaceTitle(state.city);
    const whereText = state.scope === "city" ? `en ${cityLabel}` : "online / todo el país";

    if (total === 0) {
      els.resultsCount.textContent = `0 promociones ${whereText}`;
    } else if (state.onlyToday) {
      els.resultsCount.textContent = `${total.toLocaleString("es-AR")} promos hoy (${weekdayName}) ${whereText}`;
    } else {
      els.resultsCount.textContent = `${total.toLocaleString("es-AR")} promos ${whereText}`;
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
      els.emptySwitchOnline.hidden = state.scope !== "city";
      els.emptyHint.textContent =
        state.scope === "city"
          ? `No encontramos promos ${whereText} con estos filtros. Probá mirar “Online / todo el país” o ajustar tus tarjetas Galicia.`
          : "No encontramos promos online con estos filtros. Probá relajar algún filtro o desactivar “Hoy”.";
      els.listSection.hidden = true;
      return;
    }

    els.emptyState.hidden = true;
    els.listSection.hidden = false;
    appendNextBatch();
  }

  function onFiltersChanged() {
    const matched = state.promos.filter((promo) =>
      matchesFilters(promo, state, state.cityContext, state.derivedZone)
    );
    state.filteredPromos = sortPromos(matched, state.sortBy);
    renderLocationHeader();
    renderScopeBar();
    renderCategoryChips();
    renderFilterPanelControls();
    renderResults();
    syncUrlFromState();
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
     Data Loading & Event Wiring
     -------------------------------------------------------------------------- */
  function setupInfiniteScroll() {
    if (!("IntersectionObserver" in window)) return;
    if (observer) observer.disconnect();
    observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting && state.renderedCount < state.filteredPromos.length) {
            appendNextBatch();
          }
        }
      },
      { rootMargin: "320px 0px" }
    );
    observer.observe(els.scrollSentinel);
  }

  async function loadData() {
    els.loadingState.hidden = false;
    els.errorState.hidden = true;
    els.emptyState.hidden = true;
    els.highlightsSection.hidden = true;
    els.listSection.hidden = true;

    try {
      const response = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-cache" });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const payload = await response.json();
      state.generatedAt = payload.generated_at || null;
      state.sourcesMeta = payload.sources || {};
      state.locationMeta = payload.location || {};
      if (payload.profile && Array.isArray(payload.profile.galicia_cards)) {
        state.profileDefaults.galiciaCards = payload.profile.galicia_cards;
      }

      const rawPromos = Array.isArray(payload.promos) ? payload.promos : [];
      state.promos = rawPromos.map(preparePromo);

      applyProfileAndStoredDefaults();
      await loadPlacesIndex();

      els.loadingState.hidden = true;
      renderHeaderHealth();
      await activateLocation(state.province, state.city, { persist: false });
      setupInfiniteScroll();
    } catch (err) {
      els.loadingState.hidden = true;
      els.errorState.hidden = false;
      els.errorMessage.textContent = `No pudimos leer ${DATA_URL} (${err.message}).`;
      els.lastUpdated.textContent = "Error al cargar";
      els.resultsCount.textContent = "Sin datos";
    }
  }

  function wireEvents() {
    let searchTimer = null;
    els.searchInput.addEventListener("input", () => {
      const val = els.searchInput.value;
      els.searchClear.hidden = val.length === 0;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.query = val;
        onFiltersChanged();
      }, SEARCH_DEBOUNCE_MS);
    });

    els.searchClear.addEventListener("click", () => {
      state.query = "";
      els.searchInput.value = "";
      els.searchClear.hidden = true;
      els.searchInput.focus();
      onFiltersChanged();
    });

    els.todayToggle.addEventListener("change", () => {
      state.onlyToday = els.todayToggle.checked;
      onFiltersChanged();
    });

    // Scope switcher
    els.scopeCityBtn.addEventListener("click", () => {
      if (state.scope === "city") return;
      state.scope = "city";
      persistPrefs();
      onFiltersChanged();
    });

    els.scopeOnlineBtn.addEventListener("click", () => {
      if (state.scope === "online") return;
      state.scope = "online";
      persistPrefs();
      onFiltersChanged();
    });

    // Galicia card "Todas" toggle
    els.gcardAllBtn.addEventListener("click", () => {
      if (state.selectedGaliciaCards.size === 0) {
        state.selectedGaliciaCards = new Set(state.profileDefaults.galiciaCards || ["debit_visa"]);
      } else {
        state.selectedGaliciaCards.clear();
      }
      state.galiciaCardsOverridden = true;
      persistPrefs();
      onFiltersChanged();
    });

    els.sortSelect.addEventListener("change", () => {
      state.sortBy = els.sortSelect.value;
      onFiltersChanged();
    });

    els.minDiscount.addEventListener("input", () => {
      state.minDiscount = Number(els.minDiscount.value) || 0;
      onFiltersChanged();
    });

    els.onlyNewToggle.addEventListener("change", () => {
      state.onlyNew = els.onlyNewToggle.checked;
      onFiltersChanged();
    });

    // Clear buttons
    els.clearAllBtn.addEventListener("click", clearAllFilters);
    els.panelClearBtn.addEventListener("click", clearAllFilters);
    els.emptyClearAll.addEventListener("click", clearAllFilters);
    els.emptyDisableToday.addEventListener("click", () => {
      state.onlyToday = false;
      onFiltersChanged();
    });
    els.emptySwitchOnline.addEventListener("click", () => {
      state.scope = "online";
      persistPrefs();
      onFiltersChanged();
    });

    // Location picker modal
    els.locationBtn.addEventListener("click", () => setLocationModalOpen(true));
    els.locationCloseBtn.addEventListener("click", () => setLocationModalOpen(false));
    els.locationBackdrop.addEventListener("click", () => setLocationModalOpen(false));
    els.locProvinceSelect.addEventListener("change", () => {
      state.modalProvince = els.locProvinceSelect.value;
      state.modalCityQuery = "";
      els.locCitySearch.value = "";
      renderLocationModal();
    });
    els.locCitySearch.addEventListener("input", () => {
      state.modalCityQuery = els.locCitySearch.value;
      renderModalCityList();
    });

    // Load more & Retry
    els.loadMoreBtn.addEventListener("click", appendNextBatch);
    els.retryBtn.addEventListener("click", loadData);

    // Carousel navigation
    const scrollStep = () => Math.max(280, els.highlightsTrack.clientWidth * 0.78);
    els.carouselPrev.addEventListener("click", () => {
      els.highlightsTrack.scrollBy({ left: -scrollStep(), behavior: "smooth" });
    });
    els.carouselNext.addEventListener("click", () => {
      els.highlightsTrack.scrollBy({ left: scrollStep(), behavior: "smooth" });
    });

    // Mobile filter bottom sheet
    els.mobileFilterFab.addEventListener("click", () => setSheetOpen(true));
    els.sheetCloseBtn.addEventListener("click", () => setSheetOpen(false));
    els.sheetApplyBtn.addEventListener("click", () => setSheetOpen(false));
    els.sheetBackdrop.addEventListener("click", () => setSheetOpen(false));

    // Health popover
    els.healthBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      setPopoverOpen(!state.popoverOpen);
    });
    document.addEventListener("click", (e) => {
      if (
        state.popoverOpen &&
        !els.healthPopover.contains(e.target) &&
        !els.healthBtn.contains(e.target)
      ) {
        setPopoverOpen(false);
      }
    });

    // Escape closes active overlay
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if (state.locationModalOpen) setLocationModalOpen(false);
      if (state.popoverOpen) setPopoverOpen(false);
      if (state.sheetOpen) setSheetOpen(false);
    });
  }

  function init() {
    els.todayWeekday.textContent = WEEKDAYS_ES[state.todayDay];
    setupTheme();
    readInitialParams();
    wireEvents();
    loadData();
  }

  init();
})();
