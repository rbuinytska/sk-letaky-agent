const STORE_LABELS = {
  lidl: "Lidl",
  kaufland: "Kaufland",
  tesco: "Tesco",
  billa: "Billa",
  kraj: "Kraj",
};

const CAT_EMOJI = {
  meat: "🥩",
  dairy: "🥛",
  eggs: "🥚",
  produce: "🍎",
  bakery_grocery: "🍞",
  drinks: "☕",
  sweets: "🍫",
  household: "🧻",
  other: "🛒",
};

const ALL_STORES = ["lidl", "kaufland", "tesco", "billa", "kraj"];
const ALL_CARDS = ["Lidl Plus", "Kaufland Card", "Clubcard", "Billa Bonus", "Karta KRAJ"];

const RU_TO_SK = {
  "масло": ["maslo", "olej"],
  "сливочное": ["maslo"],
  "подсолнечное": ["slnecnicovy olej"],
  "молоко": ["mlieko"],
  "курица": ["kurac"],
  "куриная": ["kurac"],
  "грудка": ["kuracie prsia"],
  "свинина": ["bravc"],
  "говядина": ["hovadz"],
  "сыр": ["syr", "eidam", "gouda", "emental"],
  "яйца": ["vajcia"],
  "творог": ["tvaroh"],
  "йогурт": ["jogurt"],
  "хлеб": ["chlieb"],
  "бананы": ["banany"],
  "яблоки": ["jablk"],
  "помидоры": ["paradajk"],
  "огурцы": ["uhork"],
  "картофель": ["zemiaky"],
  "картошка": ["zemiaky"],
  "кофе": ["kava", "espresso"],
  "чай": ["caj"],
  "сахар": ["cukor"],
  "мука": ["muka"],
  "рис": ["ryza"],
  "макароны": ["cestoviny", "spagety", "penne"],
  "бумага": ["toaletny papier", "utierk"],
  "порошок": ["praci"],
  "гель": ["gel", "praci"],
  "стирка": ["praci", "pranie"],
  "лосось": ["losos"],
  "рыба": ["ryb", "losos", "tuniak"],
  "шоколад": ["cokolad"],
  "пиво": ["pivo"],
  "вино": ["vino"],
};

function readStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function writeStorage(key, val) {
  try {
    localStorage.setItem(key, JSON.stringify(val));
  } catch {}
}

let state = {
  bundle: null,
  hasApi: false,
  settings: {
    enabled_stores: readStorage("sk_letaky_stores", null),
    owned_loyalty_cards: readStorage("sk_letaky_cards", null),
    basket_selected: readStorage("sk_letaky_basket", null),
    shopping_checked: readStorage("sk_letaky_checked", {}),
    price_targets: readStorage("sk_letaky_targets", {}),
  },
  watchlistOverride: readStorage("sk_letaky_watchlist", null),
  searchStore: "",
  searchCategory: "",
  searchTimer: null,
};

function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function stripDiacritics(text) {
  return String(text || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

function escapeRegex(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function fmtPrice(val) {
  if (val === null || val === undefined) return "—";
  return `${Number(val).toFixed(2).replace(".", ",")} €`;
}

function fmtUnit(offer) {
  if (!offer || offer.unit_price_eur == null || !offer.unit_price_base) return "—";
  const v = Number(offer.unit_price_eur);
  // Sub-cent unit prices (0,99 € / 120 ks) would otherwise all read "0,01 €".
  const num = v > 0 && v < 0.1 ? v.toFixed(3) : v.toFixed(2);
  return `${num.replace(".", ",")} €/${offer.unit_price_base}`;
}

// Parser units are stored without diacritics; show them the way the leaflet writes them.
const PACK_UNIT_LABELS = {
  kotucikov: "kotúčikov",
  kotucik: "kotúčik",
  platkov: "plátkov",
  davok: "dávok",
  davky: "dávky",
  prani: "praní",
  roli: "rolí",
  pd: "PD",
  tbl: "tbl.",
  tab: "tbl.",
  bal: "bal.",
};

function fmtPack(offer) {
  if (!offer || !offer.pack_value || !offer.pack_unit) return "";
  const unit = PACK_UNIT_LABELS[offer.pack_unit] || offer.pack_unit;
  const val = String(offer.pack_value).replace(".", ",");
  return offer.pack_count > 1 ? `${offer.pack_count}×${val} ${unit}` : `${val} ${unit}`;
}

// Kimbino pictures are thumbnails of a whole leaflet page: use them only when no product photo exists.
function isLeafletThumb(url) {
  return !!url && url.includes("kimbicdn.com");
}

function pickImage(offers, store) {
  const photo = (o) => o.image_url && !isLeafletThumb(o.image_url);
  return (
    offers.find((o) => photo(o) && o.store === store)?.image_url ||
    offers.find(photo)?.image_url ||
    offers.find((o) => o.image_url && o.store === store)?.image_url ||
    null
  );
}

const ICONS = {
  check: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
  chevron: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>',
  calendar: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/></svg>',
  card: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="2.5" y="5" width="19" height="14" rx="2"/><path d="M2.5 10h19"/></svg>',
  trash: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
  plus: '<svg class="ico ico-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
};

function parseIsoDate(iso) {
  if (!iso) return null;
  const [y, m, d] = String(iso).slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return null;
  return new Date(y, m - 1, d);
}

function fmtDay(iso) {
  const dt = parseIsoDate(iso);
  return dt ? `${dt.getDate()}. ${dt.getMonth() + 1}.` : "";
}

function daysFromToday(iso) {
  const dt = parseIsoDate(iso);
  if (!dt) return null;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((dt - today) / 86400000);
}

// Returns {text, cls} describing an offer's validity, or null.
function fmtValidity(offer) {
  if (!offer) return null;
  const startIn = daysFromToday(offer.valid_from);
  if (startIn !== null && startIn > 0) {
    return { text: startIn === 1 ? "od zajtra" : `od ${fmtDay(offer.valid_from)}`, cls: "meta-upcoming" };
  }
  const endIn = daysFromToday(offer.valid_to);
  if (endIn === null) return null;
  if (endIn < 0) return { text: "skončila", cls: "meta-ending" };
  if (endIn === 0) return { text: "končí dnes", cls: "meta-ending" };
  if (endIn === 1) return { text: "končí zajtra", cls: "meta-ending" };
  return { text: `do ${fmtDay(offer.valid_to)}`, cls: "" };
}

function validityHtml(offer) {
  const v = fmtValidity(offer);
  return v ? `<span class="meta-item ${v.cls}">${ICONS.calendar}${esc(v.text)}</span>` : "";
}

function fmtUpdated(isoTs) {
  const dt = new Date(isoTs);
  if (Number.isNaN(dt.getTime())) return String(isoTs || "").slice(0, 16).replace("T", " ");
  const time = dt.toLocaleTimeString("sk-SK", { hour: "numeric", minute: "2-digit" });
  const diff = daysFromToday(`${dt.getFullYear()}-${dt.getMonth() + 1}-${dt.getDate()}`);
  if (diff === 0) return `dnes ${time}`;
  if (diff === -1) return `včera ${time}`;
  return `${dt.getDate()}. ${dt.getMonth() + 1}. ${time}`;
}

function bestPriceText(offer) {
  return fmtUnit(offer) !== "—" ? fmtUnit(offer) : fmtPrice(offer.effective_price_eur);
}

function storeBadge(store) {
  return `<span class="badge store-${esc(store)}">${esc(STORE_LABELS[store] || store)}</span>`;
}

const ICON_RULES = [
  [/vajc/, "🥚"],
  [/tuniak|losos|ryb|kapor|pstruh/, "🐟"],
  [/kurac|sliepk|morcac|kacac/, "🍗"],
  [/voda|mineralk|mattoni|gemerka|budis|rajec|baldovska/, "💧"],
  [/pivo|radler/, "🍺"],
  [/strongbow|cider/, "🍏"],
  [/vino|prosecco|vermouth|sekt/, "🍷"],
  [/vodka|tequila|becherovka|rum|gin|liker|borovicka|marhulovica/, "🥃"],
  [/kava|espresso|cappuc|nescafe/, "☕"],
  [/cola|kofola|sprite|fanta|limonad/, "🥤"],
  [/kubik|dzus|sirup/, "🧃"],
  [/chlieb|bageta|rozok|kaizerk|pecivo/, "🥖"],
  [/croissant|donut|siska|kolac/, "🥐"],
  [/jablk/, "🍎"],
  [/banan/, "🍌"],
  [/mandarink|pomaranc|grapefruit|pomelo|citron/, "🍊"],
  [/mrkva|petrzlen/, "🥕"],
  [/rajciak|paradajk/, "🍅"],
  [/zemiaky|bataty/, "🥔"],
  [/salat|kapusta|uhork|paprika|brokolica/, "🥬"],
  [/maslo|syr|eidam|gouda|emental|mozzarella|bryndza|niva|hermelin|tofu/, "🧀"],
  [/smotana|jogurt|tvaroh|mlieko|kefir/, "🥛"],
  [/cokolad|tycink|susienk|pernik|oblatk|cukrik|keks|lentilk/, "🍫"],
  [/tampon|vlozk|deodorant|sampon|sprchov|mydlo/, "🧴"],
  [/toalet|papier|utierk/, "🧻"],
  [/praci|avivaz|jar |saponat|cistic|kapsul/, "🫧"],
  [/kesu|orech|pistaci|mandl|chips|lupienk/, "🥜"],
  [/olivy|kecup|fazul|cestoviny|ryza|muka|cukor|olej/, "🫙"],
];

function pickOfferIcon(offer) {
  const norm = offer?.normalized_name || stripDiacritics(offer?.raw_name || "");
  for (const [re, ico] of ICON_RULES) {
    if (re.test(norm)) return ico;
  }
  return CAT_EMOJI[offer?.category] || "🛒";
}

function renderThumb(offer, small = false) {
  const emoji = pickOfferIcon(offer);
  const catCls = ` cat-${esc(offer?.category || "other")}`;
  const smClass = small ? " thumb-sm" : "";
  if (offer?.image_url) {
    const caption = `${offer.raw_name || ""} — ${fmtPrice(offer.effective_price_eur)}`;
    return `
      <img class="thumb${smClass}" src="${esc(offer.image_url)}"
           data-full-src="${esc(offer.image_url)}"
           data-caption="${esc(caption)}"
           alt="${esc(offer.raw_name || "")}" loading="lazy"
           onerror="this.style.display='none';this.nextElementSibling.style.display='grid'">
      <div class="thumb-fallback${catCls}${smClass}" style="display:none">${emoji}</div>
    `;
  }
  return `<div class="thumb-fallback${catCls}${smClass}">${emoji}</div>`;
}

function updateOnlineStatus() {
  const banner = document.getElementById("offline-banner");
  if (navigator.onLine) banner.classList.add("hidden");
  else banner.classList.remove("hidden");
}

function updateThemeButton() {
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const label = isDark ? "Svetlá téma" : "Tmavá téma";
  const btn = document.getElementById("btn-theme");
  btn.title = label;
  btn.setAttribute("aria-label", label);
  document.getElementById("meta-theme-color")?.setAttribute("content", isDark ? "#12110f" : "#f4efe4");
}

function toggleTheme() {
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const next = isDark ? "light" : "dark";
  if (next === "dark") document.documentElement.setAttribute("data-theme", "dark");
  else document.documentElement.removeAttribute("data-theme");
  try {
    localStorage.setItem("sk_letaky_theme", next);
  } catch {}
  updateThemeButton();
}

function expandRuToSk(query) {
  const cleaned = query.trim().toLowerCase();
  if (!cleaned) return [];
  const terms = [];
  if (RU_TO_SK[cleaned]) terms.push(...RU_TO_SK[cleaned]);
  for (const w of cleaned.split(/[\s,;]+/)) {
    if (RU_TO_SK[w]) terms.push(...RU_TO_SK[w]);
    else if (w.length >= 4) {
      for (const [k, vals] of Object.entries(RU_TO_SK)) {
        if (k.length >= 4 && k.slice(0, 4) === w.slice(0, 4)) {
          terms.push(...vals);
          break;
        }
      }
    }
  }
  const latin = stripDiacritics(cleaned);
  if (/[a-z0-9]/.test(latin)) terms.push(latin);
  return Array.from(new Set(terms.filter(Boolean)));
}

function adjustOfferForCards(offer, ownedCards) {
  if (offer.price_loyalty_eur == null || !offer.loyalty_program) {
    return { ...offer, card_missing: false };
  }
  if (ownedCards.has(offer.loyalty_program)) {
    return { ...offer, card_missing: false };
  }
  const fallback = offer.price_promo_eur || offer.price_regular_eur;
  if (fallback == null) {
    return { ...offer, card_missing: true };
  }
  let newUnit = offer.unit_price_eur;
  if (offer.unit_price_eur && offer.effective_price_eur > 0) {
    newUnit = Number((offer.unit_price_eur * (fallback / offer.effective_price_eur)).toFixed(2));
  }
  return {
    ...offer,
    effective_price_eur: Number(fallback.toFixed(2)),
    unit_price_eur: newUnit,
    card_missing: false,
  };
}

function matchesWatchlistItem(offer, item) {
  const text = String(offer.normalized_name || "").replace(/[,;:()"]+/g, " ").replace(/\s+/g, " ").trim();
  for (const ex of item.exclude_keywords || []) {
    const reEx = new RegExp(`(?:^|[\\s,./(-])${escapeRegex(ex)}`);
    if (reEx.test(text)) return false;
  }
  for (const inc of item.include_keywords || []) {
    const reInc = new RegExp(`(?:^|[\\s,./(-])${escapeRegex(inc)}(?:$|[\\s,./)%-])`);
    if (reInc.test(text)) return true;
  }
  return false;
}

function buildDashboardView() {
  const b = state.bundle;
  if (!b) return null;

  const defaults = b.defaults || { enabled_stores: ALL_STORES, owned_loyalty_cards: ALL_CARDS };
  const enabledStores = state.settings.enabled_stores || defaults.enabled_stores;
  const ownedCardsList = state.settings.owned_loyalty_cards || defaults.owned_loyalty_cards;
  const watchlist = state.watchlistOverride || b.watchlist || [];
  const basketSelected = state.settings.basket_selected || watchlist.map((w) => w.id);
  const targets = state.settings.price_targets || {};

  const enabledSet = new Set(enabledStores);
  const ownedSet = new Set(ownedCardsList);
  const basketSet = new Set(basketSelected);

  const adjustedOffers = (b.offers || [])
    .filter((o) => enabledSet.has(o.store))
    .map((o) => adjustOfferForCards(o, ownedSet));

  const comparisons = watchlist.map((item) => {
    const matched = adjustedOffers
      .filter((o) => matchesWatchlistItem(o, item))
      .map((o) => {
        const isPref = o.unit_price_eur != null && o.unit_price_base === item.preferred_unit;
        const sortPrice = isPref ? Number(o.unit_price_eur) : Number(o.effective_price_eur);
        return { offer: o, sort_price: sortPrice, is_preferred_unit: isPref };
      })
      .sort((a, b2) => {
        if (a.offer.card_missing !== b2.offer.card_missing) return a.offer.card_missing ? 1 : -1;
        if (a.is_preferred_unit !== b2.is_preferred_unit) return a.is_preferred_unit ? -1 : 1;
        return a.sort_price - b2.sort_price;
      });

    let best = matched[0] || null;
    const runnerUp =
      (best && matched.slice(1).find((m) => m.offer.store !== best.offer.store)) ||
      matched[1] ||
      null;

    let bestOffer = best ? { ...best.offer, sort_price: best.sort_price, is_preferred_unit: best.is_preferred_unit } : null;
    if (bestOffer && (!bestOffer.image_url || isLeafletThumb(bestOffer.image_url))) {
      bestOffer.image_url = pickImage([bestOffer, ...matched.map((m) => m.offer)], bestOffer.store);
    }

    const targetVal = targets[item.id];
    const targetHit = !!(bestOffer && targetVal != null && bestOffer.sort_price <= Number(targetVal));

    let savingsSameUnit = null;
    if (
      bestOffer &&
      runnerUp &&
      bestOffer.unit_price_eur != null &&
      runnerUp.offer.unit_price_eur != null &&
      bestOffer.unit_price_base === runnerUp.offer.unit_price_base &&
      runnerUp.offer.unit_price_eur - bestOffer.unit_price_eur >= 0.05
    ) {
      savingsSameUnit = {
        diff: Number((runnerUp.offer.unit_price_eur - bestOffer.unit_price_eur).toFixed(2)),
        unit: bestOffer.unit_price_base,
      };
    }

    return {
      id: item.id,
      name_ru: item.name_ru,
      preferred_unit: item.preferred_unit,
      in_basket: basketSet.has(item.id),
      target_price: targetVal ?? null,
      target_hit: targetHit,
      savings: savingsSameUnit,
      best: bestOffer,
      runner_up: runnerUp ? { ...runnerUp.offer, sort_price: runnerUp.sort_price } : null,
      matches: matched.slice(0, 12).map((m) => ({ ...m.offer, sort_price: m.sort_price })),
      _rawMatches: matched,
    };
  });

  // Basket route optimization over active basket items
  const activeComps = comparisons.filter((c) => c.in_basket);
  const perItemStoreMin = activeComps.map((c) => {
    const map = {};
    for (const m of c._rawMatches) {
      const st = m.offer.store;
      if (map[st] === undefined || m.sort_price < map[st]) map[st] = m.sort_price;
    }
    return map;
  });

  const activeStores = Array.from(enabledSet).sort();
  const singleTotals = {};
  for (const st of activeStores) {
    let covered = 0;
    let total = 0;
    for (const m of perItemStoreMin) {
      if (m[st] !== undefined) {
        covered += 1;
        total += m[st];
      }
    }
    singleTotals[st] = { covered, total: Number(total.toFixed(2)) };
  }

  let bestTwo = null;
  if (activeStores.length >= 2) {
    for (let i = 0; i < activeStores.length; i++) {
      for (let j = i + 1; j < activeStores.length; j++) {
        const s1 = activeStores[i];
        const s2 = activeStores[j];
        let covered = 0;
        let total = 0;
        for (const m of perItemStoreMin) {
          const opts = [m[s1], m[s2]].filter((v) => v !== undefined);
          if (opts.length) {
            covered += 1;
            total += Math.min(...opts);
          }
        }
        total = Number(total.toFixed(2));
        if (!bestTwo || covered > bestTwo.covered || (covered === bestTwo.covered && total < bestTwo.total)) {
          bestTwo = { stores: [s1, s2], covered, total };
        }
      }
    }
  }

  const optimalStores = bestTwo ? bestTwo.stores : activeStores;
  const optimalGrouped = {};
  for (const comp of activeComps) {
    if (!comp._rawMatches.length) continue;
    const chosen =
      comp._rawMatches.find((m) => optimalStores.includes(m.offer.store)) ||
      comp._rawMatches[0];
    if (!chosen) continue;
    const st = chosen.offer.store;
    const offerCopy = { ...chosen.offer };
    if (!offerCopy.image_url || isLeafletThumb(offerCopy.image_url)) {
      offerCopy.image_url = pickImage([offerCopy, ...comp._rawMatches.map((m) => m.offer)], st);
    }
    optimalGrouped[st] = optimalGrouped[st] || [];
    optimalGrouped[st].push({
      item_id: comp.id,
      name_ru: comp.name_ru,
      offer: offerCopy,
      sort_price: chosen.sort_price,
    });
  }

  const topDiscounts = adjustedOffers
    .filter((o) => o.price_regular_eur && o.price_regular_eur > o.effective_price_eur)
    .sort(
      (a, b2) =>
        (b2.price_regular_eur - b2.effective_price_eur) / b2.price_regular_eur -
        (a.price_regular_eur - a.effective_price_eur) / a.price_regular_eur
    )
    .slice(0, 20);

  return {
    run: b.run,
    settings: {
      enabled_stores: enabledStores,
      owned_loyalty_cards: ownedCardsList,
      basket_selected: basketSelected,
      shopping_checked: state.settings.shopping_checked || {},
      price_targets: targets,
    },
    watchlist: comparisons,
    basket_plan: {
      items_covered: activeComps.filter((c) => c.best !== null).length,
      total_items: activeComps.length,
      single_store_totals: singleTotals,
      best_two_stores: bestTwo,
    },
    store_shopping_lists: { optimal_two: optimalGrouped },
    top_discounts: topDiscounts,
    adjusted_offers: adjustedOffers,
  };
}

async function detectBackendAndLoad() {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 900);
    const r = await fetch("./api/health", { signal: ctrl.signal });
    clearTimeout(timer);
    state.hasApi = r.ok;
  } catch {
    state.hasApi = false;
  }

  const btnRef = document.getElementById("btn-refresh");
  const refLabel = state.hasApi ? "Stiahnuť nové letáky" : "Obnoviť dáta";
  btnRef.title = refLabel;
  btnRef.setAttribute("aria-label", refLabel);
  document.getElementById("btn-refresh-label").textContent = state.hasApi ? "Aktualizovať" : "Obnoviť";

  await loadBundle(false);
}

function mergeNewDefaults(savedList, knownKey, priorBaseline, allDefaults) {
  if (!Array.isArray(savedList)) return { list: savedList, changed: false };
  const known = readStorage(knownKey, priorBaseline);
  const newlyAdded = allDefaults.filter((x) => !known.includes(x) && !savedList.includes(x));
  writeStorage(knownKey, allDefaults);
  if (!newlyAdded.length) return { list: savedList, changed: false };
  return { list: [...savedList, ...newlyAdded], changed: true };
}

async function loadBundle(bustCache = false) {
  const url = bustCache ? `./data/latest.json?t=${Date.now()}` : "./data/latest.json";
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  state.bundle = await res.json();

  if (state.hasApi) {
    try {
      const dashRes = await fetch("./api/dashboard");
      if (dashRes.ok) {
        const srv = await dashRes.json();
        if (srv.settings) {
          state.settings.enabled_stores = state.settings.enabled_stores || srv.settings.enabled_stores;
          state.settings.owned_loyalty_cards =
            state.settings.owned_loyalty_cards || srv.settings.owned_loyalty_cards;
          if (!state.settings.basket_selected && srv.settings.basket_selected) {
            state.settings.basket_selected = srv.settings.basket_selected;
          }
          state.settings.shopping_checked = {
            ...(srv.settings.shopping_checked || {}),
            ...(state.settings.shopping_checked || {}),
          };
          state.settings.price_targets = {
            ...(srv.settings.price_targets || {}),
            ...(state.settings.price_targets || {}),
          };
        }
      }
    } catch {}
  }

  const priorStores = ["lidl", "kaufland", "tesco", "billa"];
  const priorCards = ["Lidl Plus", "Kaufland Card", "Clubcard", "Billa Bonus"];
  const patch = {};
  if (Array.isArray(state.settings.enabled_stores)) {
    const m = mergeNewDefaults(state.settings.enabled_stores, "sk_letaky_known_stores", priorStores, ALL_STORES);
    if (m.changed) {
      state.settings.enabled_stores = m.list;
      writeStorage("sk_letaky_stores", m.list);
      patch.enabled_stores = m.list;
    }
  } else {
    writeStorage("sk_letaky_known_stores", ALL_STORES);
  }
  if (Array.isArray(state.settings.owned_loyalty_cards)) {
    const m = mergeNewDefaults(state.settings.owned_loyalty_cards, "sk_letaky_known_cards", priorCards, ALL_CARDS);
    if (m.changed) {
      state.settings.owned_loyalty_cards = m.list;
      writeStorage("sk_letaky_cards", m.list);
      patch.owned_loyalty_cards = m.list;
    }
  } else {
    writeStorage("sk_letaky_known_cards", ALL_CARDS);
  }
  if (state.hasApi && Object.keys(patch).length > 0) {
    try {
      await fetch("./api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
    } catch {}
  }

  renderAll();
}

async function syncSettings(partial) {
  if (partial.enabled_stores !== undefined) {
    state.settings.enabled_stores = partial.enabled_stores;
    writeStorage("sk_letaky_stores", partial.enabled_stores);
  }
  if (partial.owned_loyalty_cards !== undefined) {
    state.settings.owned_loyalty_cards = partial.owned_loyalty_cards;
    writeStorage("sk_letaky_cards", partial.owned_loyalty_cards);
  }
  if (partial.basket_selected !== undefined) {
    state.settings.basket_selected = partial.basket_selected;
    writeStorage("sk_letaky_basket", partial.basket_selected);
  }
  if (partial.shopping_checked !== undefined) {
    state.settings.shopping_checked = partial.shopping_checked;
    writeStorage("sk_letaky_checked", partial.shopping_checked);
  }
  if (partial.price_targets !== undefined) {
    state.settings.price_targets = partial.price_targets;
    writeStorage("sk_letaky_targets", partial.price_targets);
  }

  renderAll();

  if (state.hasApi) {
    try {
      await fetch("./api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(partial),
      });
    } catch {}
  }
}

function renderAll() {
  const d = buildDashboardView();
  if (!d) return;

  const upd = document.getElementById("last-updated");
  if (d.run) {
    upd.textContent = `Ceny ${fmtUpdated(d.run.finished_at)} · ${d.run.total_offers} ponúk`;
    upd.title = `Aktualizované: ${d.run.finished_at}`;
  } else {
    upd.textContent = "Žiadne údaje — obnovte dáta";
  }

  renderRouteSummary(d);
  renderWatchlistCards(d);
  renderInStoreLists(d);
  renderTargets(d);
  renderTopDiscounts(d);
  renderSettings(d);
  if (document.getElementById("tab-search").classList.contains("active")) {
    runSearch();
  }
}

function renderRouteSummary(d) {
  const el = document.getElementById("route-summary");
  const plan = d.basket_plan || {};
  const entries = Object.entries(plan.single_store_totals || {}).sort(
    (a, b) => b[1].covered - a[1].covered || a[1].total - b[1].total
  );
  const bestSingle = entries[0];
  const two = plan.best_two_stores;

  const total = plan.total_items || 0;
  if (!total) {
    el.innerHTML = `
      <div class="route-top"><span class="route-eyebrow">Najlacnejší nákup</span></div>
      <div class="route-alt" style="border:none;margin:6px 0 0;padding:0">Košík je prázdny — označte produkty nižšie.</div>
    `;
    return;
  }

  // Primary = best 2-store combo if available, otherwise best single store.
  const primary = two
    ? { stores: two.stores, covered: two.covered, total: two.total }
    : bestSingle
      ? { stores: [bestSingle[0]], covered: bestSingle[1].covered, total: bestSingle[1].total }
      : null;

  const showAlt = two && bestSingle;

  el.innerHTML = `
    <div class="route-top">
      <span class="route-eyebrow">${two ? "Najlacnejší nákup v 2 obchodoch" : "Najlacnejší nákup"}</span>
      ${primary ? `<span class="route-coverage num">${primary.covered}/${total} pol.</span>` : ""}
    </div>
    ${
      primary
        ? `
      <div class="route-total num">~${fmtPrice(primary.total)}</div>
      <div class="route-stores">${primary.stores.map(storeBadge).join('<span aria-hidden="true">+</span>')}</div>
    `
        : `<div class="route-alt" style="border:none;margin:6px 0 0;padding:0">Žiadne údaje pre zapnuté obchody.</div>`
    }
    ${
      showAlt || primary
        ? `
      <div class="route-alt">
        <div class="route-alt-info">
          ${
            showAlt
              ? `<span>Len 1 obchod: <strong>${esc(STORE_LABELS[bestSingle[0]] || bestSingle[0])}</strong> · <span class="num">${bestSingle[1].covered}/${total} pol. · ~${fmtPrice(bestSingle[1].total)}</span></span>`
              : ""
          }
        </div>
        ${primary ? `<button id="btn-go-instore" class="route-cta" type="button">Zoznam v obchode →</button>` : ""}
      </div>
    `
        : ""
    }
  `;
}

function renderWatchlistCards(d) {
  const container = document.getElementById("watchlist-cards");
  if (!d.watchlist.length) {
    container.innerHTML = `<div class="card full-span">Košík je prázdny. Kliknite na „+ Produkt“ pre pridanie položiek.</div>`;
    return;
  }

  const matched = d.watchlist.filter((item) => !!item.best);
  const missing = d.watchlist.filter((item) => !item.best);

  const matchedHtml = matched
    .map((item) => {
      const b = item.best;
      const ru = item.runner_up;
      const packStr = fmtPack(b);
      const loyHtml = b.loyalty_program
        ? `<span class="meta-item" style="color:var(--loyalty)">${ICONS.card}${esc(b.loyalty_program)}${b.card_missing ? " (bez karty)" : ""}</span>`
        : "";
      const fireHtml = item.target_hit ? `<span class="chip chip-fire">Cieľ ≤ ${fmtPrice(item.target_price)}</span>` : "";
      const saveHtml = item.savings
        ? `<span class="chip chip-save num">−${fmtPrice(item.savings.diff)}/${esc(item.savings.unit)}</span>`
        : "";
      const ruHtml = ru
        ? `<span class="meta-item num">2. ${esc(STORE_LABELS[ru.store] || ru.store)} ${bestPriceText(ru)}</span>`
        : "";

      const drawerRows = (item.matches || [])
        .map(
          (m, idx) => `
          <div class="drawer-row ${idx === 0 ? "is-best" : ""}">
            <span class="drawer-name">${storeBadge(m.store)}<span>${esc(m.raw_name)}</span></span>
            <span class="drawer-price">
              <strong>${bestPriceText(m)}</strong>
              ${fmtUnit(m) !== "—" ? `<small>${fmtPrice(m.effective_price_eur)}</small>` : ""}
            </span>
          </div>
        `
        )
        .join("");

      return `
        <article class="offer-card edge-${esc(b.store)} ${item.target_hit ? "target-hit" : ""} ${item.in_basket ? "" : "is-off"}">
          <div class="card-media-row">
            ${renderThumb(b, false)}
            <div class="card-media-body">
              <h3 class="offer-title">${esc(item.name_ru)}</h3>
              <div class="offer-price-row">
                <div class="offer-tags">
                  ${storeBadge(b.store)}
                  ${saveHtml}
                  ${fireHtml}
                </div>
                <div class="offer-price-col">
                  <div class="unit-price">${bestPriceText(b)}</div>
                  <div class="pack-price">${fmtPrice(b.effective_price_eur)}${packStr ? ` · ${esc(packStr)}` : ""}</div>
                </div>
              </div>
            </div>
          </div>
          <div class="offer-raw" title="${esc(b.raw_name)}">${esc(b.raw_name)}</div>
          <div class="offer-meta">
            ${validityHtml(b)}
            ${loyHtml}
            ${ruHtml}
          </div>
          <div class="offer-actions">
            <label class="basket-chip">
              <input type="checkbox" class="basket-toggle" data-id="${esc(item.id)}" ${item.in_basket ? "checked" : ""}>
              <span class="tick">${ICONS.check}</span>
              <span class="label-on">V košíku</span><span class="label-off">Pridať do košíka</span>
            </label>
            <button class="btn btn-ghost toggle-drawer" data-id="${esc(item.id)}" type="button" aria-expanded="false" aria-controls="drawer-${esc(item.id)}">
              Ponuky (${item.matches.length}) ${ICONS.chevron}
            </button>
          </div>
          <div class="drawer hidden" id="drawer-${esc(item.id)}">
            ${drawerRows}
            <div class="drawer-footer">
              <button class="btn btn-danger-ghost delete-watch" data-id="${esc(item.id)}" type="button">${ICONS.trash} Odstrániť zo zoznamu</button>
            </div>
          </div>
        </article>
      `;
    })
    .join("");

  const missingHtml = missing.length
    ? `
      <div class="card full-span missing-card">
        <h2>Momentálne mimo akcie (${missing.length})</h2>
        ${missing
          .map(
            (item) => `
            <div class="missing-row">
              <label class="basket-chip">
                <input type="checkbox" class="basket-toggle" data-id="${esc(item.id)}" ${item.in_basket ? "checked" : ""}>
                <span class="tick">${ICONS.check}</span>
                <span>${esc(item.name_ru)}</span>
              </label>
              <button class="btn btn-icon delete-watch" data-id="${esc(item.id)}" type="button" title="Odstrániť" aria-label="Odstrániť ${esc(item.name_ru)}">${ICONS.trash}</button>
            </div>
          `
          )
          .join("")}
      </div>
    `
    : "";

  container.innerHTML = matchedHtml + missingHtml;
}

function renderInStoreLists(d) {
  const progressEl = document.getElementById("instore-progress");
  const container = document.getElementById("instore-lists");
  const grouped = d.store_shopping_lists?.optimal_two || {};
  const entries = Object.entries(grouped);
  const checkedMap = d.settings.shopping_checked || {};

  if (!entries.length) {
    progressEl.classList.add("hidden");
    container.innerHTML = `<div class="card">Označte potrebné produkty v režime „Porovnanie cien“, aby sa vytvoril nákupný zoznam podľa obchodov.</div>`;
    return;
  }

  const allItems = entries.flatMap(([, items]) => items);
  const checkedCount = allItems.filter((it) => !!checkedMap[it.item_id]).length;
  const estTotal = allItems.reduce((sum, it) => sum + Number(it.offer.effective_price_eur || 0), 0);
  const pct = allItems.length ? Math.round((checkedCount / allItems.length) * 100) : 0;

  progressEl.classList.remove("hidden");
  progressEl.innerHTML = `
    <div class="progress-head">
      <div>
        <div class="progress-count num">${checkedCount} <small>z ${allItems.length} v košíku</small></div>
        <div class="progress-sub num">Odhad spolu ~${fmtPrice(estTotal)}</div>
      </div>
      ${checkedCount ? `<button id="btn-clear-checked" class="btn btn-secondary" type="button">Začať znova</button>` : ""}
    </div>
    <div class="progress-track" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><div class="progress-fill" style="width:${pct}%"></div></div>
  `;

  container.innerHTML = entries
    .map(([store, items]) => {
      const subtotal = items.reduce((s, it) => s + Number(it.offer.effective_price_eur || 0), 0);
      const done = items.filter((it) => !!checkedMap[it.item_id]).length;
      const rows = items
        .map((entry) => {
          const o = entry.offer;
          const isChecked = !!checkedMap[entry.item_id];
          const loy = o.loyalty_program ? ` · ${o.loyalty_program}` : "";
          return `
            <label class="check-item ${isChecked ? "checked" : ""}">
              <input type="checkbox" class="store-check" data-id="${esc(entry.item_id)}" ${isChecked ? "checked" : ""}>
              <span class="check-circle">${ICONS.check}</span>
              ${renderThumb(o, true)}
              <div class="check-body">
                <div class="check-name">${esc(entry.name_ru)}</div>
                <div class="check-raw">${esc(o.raw_name)}${esc(loy)}</div>
              </div>
              <div class="check-price">
                <strong>${fmtPrice(o.effective_price_eur)}</strong>
                ${fmtUnit(o) !== "—" ? `<small>${fmtUnit(o)}</small>` : ""}
              </div>
            </label>
          `;
        })
        .join("");

      return `
        <div class="card store-list-card edge-${esc(store)}">
          <div class="store-list-head">
            <h2>${storeBadge(store)} <span class="num" style="font-size:13px;color:var(--muted)">${done}/${items.length}</span></h2>
            <span class="num">~${fmtPrice(subtotal)}</span>
          </div>
          ${rows}
        </div>
      `;
    })
    .join("");
}

function renderTargets(d) {
  const container = document.getElementById("targets-list");
  const targets = d.settings?.price_targets || {};
  container.innerHTML = d.watchlist
    .map(
      (it) => `
      <label class="target-row">
        <span>${esc(it.name_ru)} <small>€/${esc(it.preferred_unit)}</small></span>
        <input type="number" inputmode="decimal" step="0.05" min="0" class="target-input" data-id="${esc(it.id)}"
               placeholder="—" value="${targets[it.id] ?? ""}">
      </label>
    `
    )
    .join("");
}

function renderTopDiscounts(d) {
  const container = document.getElementById("top-discounts");
  const list = d.top_discounts || [];
  if (!list.length) {
    container.innerHTML = `<div class="card full-span empty-state">V tomto behu nie sú položky s uvedenou pôvodnou cenou.</div>`;
    return;
  }
  container.innerHTML = list
    .map((o) => {
      const pct =
        o.discount_pct ||
        (o.price_regular_eur ? Math.round((1 - o.effective_price_eur / o.price_regular_eur) * 100) : null);
      return `
      <article class="offer-card edge-${esc(o.store)}">
        <div class="card-media-row">
          ${renderThumb(o, false)}
          <div class="card-media-body">
            <h3 class="offer-title">${esc(o.raw_name)}</h3>
            <div class="offer-price-row">
              <div class="offer-tags">
                ${storeBadge(o.store)}
                ${pct ? `<span class="disc-badge num">−${pct} %</span>` : ""}
              </div>
              <div class="offer-price-col">
                <div class="unit-price">${fmtPrice(o.effective_price_eur)}</div>
                <div class="pack-price"><s>${fmtPrice(o.price_regular_eur)}</s>${fmtUnit(o) !== "—" ? ` · ${fmtUnit(o)}` : ""}</div>
              </div>
            </div>
            <div class="offer-meta" style="margin-top:6px">${validityHtml(o)}</div>
          </div>
        </div>
      </article>
    `;
    })
    .join("");
}

function renderSettings(d) {
  const enabled = new Set(d.settings?.enabled_stores || []);
  const cards = new Set(d.settings?.owned_loyalty_cards || []);

  document.getElementById("settings-stores").innerHTML = ALL_STORES.map(
    (s) => `
      <label class="toggle-pill">
        <input type="checkbox" class="cfg-store" value="${s}" ${enabled.has(s) ? "checked" : ""}>
        ${storeBadge(s)}
      </label>
    `
  ).join("");

  document.getElementById("settings-cards").innerHTML = ALL_CARDS.map(
    (c) => `
      <label class="toggle-pill">
        <input type="checkbox" class="cfg-card" value="${esc(c)}" ${cards.has(c) ? "checked" : ""}>
        <span>${esc(c)}</span>
      </label>
    `
  ).join("");

  const health = document.getElementById("parser-health");
  const statuses = d.run?.store_statuses || [];
  health.innerHTML = statuses.length
    ? statuses
        .map(
          (st) => `
        <div class="health-row">
          <span style="display:flex;align-items:center">
            <span class="status-dot ${st.status === "ok" ? "" : "warn"}"></span>
            <span><strong>${esc(STORE_LABELS[st.store] || st.store)}</strong><small>${esc(st.adapter)}</small></span>
          </span>
          <strong class="num">${st.offers_count} pol.</strong>
        </div>
      `
        )
        .join("")
    : `<p class="hint">Zatiaľ žiadne dokončené sťahovania.</p>`;
}

function runSearch() {
  const d = buildDashboardView();
  if (!d) return;

  const q = document.getElementById("search-input").value.trim();
  const sort = document.getElementById("search-sort").value;
  const maxPriceRaw = document.getElementById("search-max-price").value.trim();
  const maxPrice = maxPriceRaw && Number(maxPriceRaw) > 0 ? Number(maxPriceRaw) : null;
  const onlyActive = document.getElementById("search-only-active").checked;
  const onlyDiscounted = document.getElementById("search-only-discounted").checked;
  const onlyLoyalty = document.getElementById("search-only-loyalty").checked;

  const terms = expandRuToSk(q);
  const todayIso = new Date().toISOString().slice(0, 10);

  let items = d.adjusted_offers.filter((o) => {
    if (state.searchStore && o.store !== state.searchStore) return false;
    if (state.searchCategory && o.category !== state.searchCategory) return false;
    if (terms.length && !terms.some((t) => o.normalized_name.includes(t))) return false;
    if (onlyActive) {
      if (o.valid_from && todayIso < o.valid_from) return false;
      if (o.valid_to && todayIso > o.valid_to) return false;
    }
    if (onlyDiscounted && !(o.price_regular_eur && o.price_regular_eur > o.effective_price_eur)) return false;
    if (onlyLoyalty && !o.loyalty_program) return false;
    if (maxPrice !== null && o.effective_price_eur > maxPrice) return false;
    return true;
  });

  // €/kg, €/l and €/ks can't be compared with each other: rank within one unit, putting the
  // unit most results use first, and items without a unit price last (by pack price).
  const unitCount = {};
  for (const o of items) {
    if (o.unit_price_eur != null && o.unit_price_base) unitCount[o.unit_price_base] = (unitCount[o.unit_price_base] || 0) + 1;
  }
  const unitRank = (o) =>
    o.unit_price_eur != null && o.unit_price_base ? -(unitCount[o.unit_price_base] || 0) : Number.POSITIVE_INFINITY;

  items.sort((a, b2) => {
    if (sort === "price") return a.effective_price_eur - b2.effective_price_eur;
    if (sort === "discount") return (b2.discount_pct || 0) - (a.discount_pct || 0);
    const ra = unitRank(a);
    const rb = unitRank(b2);
    if (ra !== rb) return ra < rb ? -1 : 1;
    if (ra === Number.POSITIVE_INFINITY) return a.effective_price_eur - b2.effective_price_eur;
    // Two units used equally often: keep them in separate blocks.
    if (a.unit_price_base !== b2.unit_price_base) return a.unit_price_base.localeCompare(b2.unit_price_base);
    return a.unit_price_eur - b2.unit_price_eur;
  });

  const totalCount = items.length;
  items = items.slice(0, 100);

  document.getElementById("search-meta").textContent =
    totalCount > 100 ? `${totalCount} ponúk · zobrazených prvých 100` : `${totalCount} ponúk`;
  updateFilterBadge();
  const container = document.getElementById("search-results");
  if (!items.length) {
    container.innerHTML = `<div class="card full-span empty-state">Nič sa nenašlo.<br>Skúste iný výraz (maslo, syr, káva) alebo menej filtrov.</div>`;
    return;
  }

  container.innerHTML = items
    .map((o) => {
      const packStr = fmtPack(o);
      const loy = o.loyalty_program
        ? `<span class="meta-item" style="color:var(--loyalty)">${ICONS.card}${esc(o.loyalty_program)}</span>`
        : "";
      const disc = o.discount_pct ? `<span class="chip chip-disc num">−${o.discount_pct} %</span>` : "";
      const unitBase = o.unit_price_base || "kg";
      const quickKeyword = o.normalized_name.split(",")[0].split(" ").slice(0, 3).join(" ");
      return `
        <article class="offer-card edge-${esc(o.store)}">
          <div class="card-media-row">
            ${renderThumb(o, false)}
            <div class="card-media-body">
              <h3 class="offer-title">${esc(o.raw_name)}</h3>
              <div class="offer-price-row">
                <div class="offer-tags">
                  ${storeBadge(o.store)}
                  ${disc}
                </div>
                <div class="offer-price-col">
                  <div class="unit-price">${bestPriceText(o)}</div>
                  <div class="pack-price">${fmtPrice(o.effective_price_eur)}${packStr ? ` · ${esc(packStr)}` : ""}</div>
                </div>
              </div>
            </div>
          </div>
          <div class="offer-actions">
            <div class="offer-meta" style="margin:0">
              ${validityHtml(o)}
              ${loy}
            </div>
            <button class="btn btn-add-quick" type="button"
                    data-name="${esc(o.raw_name.split(',')[0].slice(0, 50))}"
                    data-kw="${esc(quickKeyword)}"
                    data-unit="${esc(unitBase)}">${ICONS.plus} Do košíka</button>
          </div>
        </article>
      `;
    })
    .join("");
}

async function addWatchlistItem(payload) {
  const list = [...(state.watchlistOverride || state.bundle?.watchlist || [])];
  const baseId = stripDiacritics(payload.name_ru).replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || `item_${Date.now()}`;
  let newId = baseId;
  let idx = 2;
  const ids = new Set(list.map((x) => x.id));
  while (ids.has(newId)) {
    newId = `${baseId}_${idx++}`;
  }

  const newItem = {
    id: newId,
    name_ru: payload.name_ru.trim(),
    include_keywords: payload.include_keywords.map(stripDiacritics).filter(Boolean),
    exclude_keywords: (payload.exclude_keywords || []).map(stripDiacritics).filter(Boolean),
    preferred_unit: payload.preferred_unit || "kg",
    query_slugs: (payload.query_slugs || []).map((s) => stripDiacritics(s).replace(/\s+/g, "-")).filter(Boolean),
  };

  if (state.hasApi) {
    try {
      const res = await fetch("./api/watchlist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const created = await res.json();
        newItem.id = created.id;
      }
    } catch {}
  }

  list.push(newItem);
  state.watchlistOverride = list;
  writeStorage("sk_letaky_watchlist", list);

  const selected = new Set(state.settings.basket_selected || list.map((x) => x.id));
  selected.add(newItem.id);
  await syncSettings({ basket_selected: Array.from(selected) });
}

async function deleteWatchlistItem(itemId) {
  const list = (state.watchlistOverride || state.bundle?.watchlist || []).filter((x) => x.id !== itemId);
  state.watchlistOverride = list;
  writeStorage("sk_letaky_watchlist", list);

  if (state.hasApi) {
    try {
      await fetch(`./api/watchlist/${encodeURIComponent(itemId)}`, { method: "DELETE" });
    } catch {}
  }

  const selected = (state.settings.basket_selected || list.map((x) => x.id)).filter((x) => x !== itemId);
  await syncSettings({ basket_selected: selected });
}

async function triggerRefresh() {
  const btn = document.getElementById("btn-refresh");
  const banner = document.getElementById("refresh-banner");
  btn.disabled = true;
  banner.classList.remove("hidden");

  if (!state.hasApi) {
    banner.textContent = "↻ Načítavam najnovší prehľad cien...";
    try {
      await loadBundle(true);
      banner.textContent = `✅ Dáta obnovené (${state.bundle?.run?.total_offers || 0} ponúk)`;
    } catch (err) {
      banner.textContent = `❌ Nepodarilo sa načítať dáta: ${err.message}`;
    } finally {
      btn.disabled = false;
      setTimeout(() => banner.classList.add("hidden"), 3500);
    }
    return;
  }

  banner.textContent = "⏳ Sťahujem letáky (Lidl, Kaufland, Tesco, Billa, Kraj)...";
  try {
    await fetch("./api/refresh", { method: "POST" });
    const poll = setInterval(async () => {
      try {
        const r = await fetch("./api/refresh/status");
        const st = await r.json();
        if (st.status === "done") {
          clearInterval(poll);
          btn.disabled = false;
          banner.textContent = `✅ Aktualizované! Načítaných ponúk: ${st.offers_count}`;
          await loadBundle(true);
          setTimeout(() => banner.classList.add("hidden"), 4000);
        } else if (st.status === "error") {
          clearInterval(poll);
          btn.disabled = false;
          banner.textContent = `❌ Chyba aktualizácie: ${st.last_error}`;
        }
      } catch {
        clearInterval(poll);
        btn.disabled = false;
      }
    }, 1500);
  } catch (err) {
    btn.disabled = false;
    banner.textContent = `❌ Nepodarilo sa spustiť aktualizáciu: ${err.message}`;
  }
}

function updateFilterBadge() {
  const badge = document.getElementById("active-filters-badge");
  if (!badge) return;
  let count = 0;
  if (document.getElementById("search-max-price").value.trim()) count += 1;
  if (document.getElementById("search-sort").value !== "unit_price") count += 1;
  if (document.getElementById("search-only-active").checked) count += 1;
  if (document.getElementById("search-only-discounted").checked) count += 1;
  if (document.getElementById("search-only-loyalty").checked) count += 1;
  if (count > 0) {
    badge.textContent = String(count);
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }
}

function bindEvents() {
  document.getElementById("btn-theme").addEventListener("click", toggleTheme);

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      document.querySelectorAll(".nav-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.tab === tab);
      });
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      document.getElementById(`tab-${tab}`).classList.add("active");
      window.scrollTo(0, 0);
      if (tab === "search") runSearch();
    });
  });

  document.getElementById("route-summary").addEventListener("click", (e) => {
    const cta = e.target.closest("#btn-go-instore");
    if (!cta) return;
    document.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.submode === "instore");
    });
    document.querySelectorAll(".submode").forEach((m) => m.classList.remove("active"));
    document.getElementById("submode-instore").classList.add("active");
  });

  const btnToggleFilters = document.getElementById("btn-toggle-filters");
  const searchExtras = document.getElementById("search-extras");
  if (btnToggleFilters && searchExtras) {
    btnToggleFilters.addEventListener("click", () => {
      const isOpen = searchExtras.classList.toggle("is-open");
      btnToggleFilters.setAttribute("aria-expanded", String(isOpen));
    });
  }

  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".submode").forEach((m) => m.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`submode-${btn.dataset.submode}`).classList.add("active");
    });
  });

  document.getElementById("watchlist-cards").addEventListener("click", async (e) => {
    const toggleBtn = e.target.closest(".toggle-drawer");
    if (toggleBtn) {
      const drawer = document.getElementById(`drawer-${toggleBtn.dataset.id}`);
      if (drawer) {
        const isHidden = drawer.classList.toggle("hidden");
        toggleBtn.setAttribute("aria-expanded", String(!isHidden));
      }
      return;
    }
    const delBtn = e.target.closest(".delete-watch");
    if (delBtn) {
      await deleteWatchlistItem(delBtn.dataset.id);
    }
  });

  document.getElementById("watchlist-cards").addEventListener("change", async (e) => {
    const chk = e.target.closest(".basket-toggle");
    if (!chk) return;
    const current = state.settings.basket_selected || (state.watchlistOverride || state.bundle?.watchlist || []).map((w) => w.id);
    const selected = new Set(current);
    if (chk.checked) selected.add(chk.dataset.id);
    else selected.delete(chk.dataset.id);
    await syncSettings({ basket_selected: Array.from(selected) });
  });

  document.getElementById("instore-progress").addEventListener("click", async (e) => {
    if (e.target.id === "btn-clear-checked") {
      await syncSettings({ shopping_checked: {} });
    }
  });

  document.getElementById("instore-lists").addEventListener("change", async (e) => {
    const chk = e.target.closest(".store-check");
    if (!chk) return;
    const next = { ...(state.settings.shopping_checked || {}), [chk.dataset.id]: chk.checked };
    await syncSettings({ shopping_checked: next });
  });

  document.getElementById("search-input").addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(runSearch, 180);
  });
  document.getElementById("search-max-price").addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(runSearch, 200);
  });
  document.getElementById("search-cat-pills").addEventListener("click", (e) => {
    const pill = e.target.closest(".pill");
    if (!pill) return;
    document.querySelectorAll("#search-cat-pills .pill").forEach((p) => p.classList.remove("active"));
    pill.classList.add("active");
    state.searchCategory = pill.dataset.cat || "";
    runSearch();
  });
  document.getElementById("search-store-pills").addEventListener("click", (e) => {
    const pill = e.target.closest(".pill");
    if (!pill) return;
    document.querySelectorAll("#search-store-pills .pill").forEach((p) => p.classList.remove("active"));
    pill.classList.add("active");
    state.searchStore = pill.dataset.store || "";
    runSearch();
  });
  document.getElementById("search-sort").addEventListener("change", runSearch);
  document.getElementById("search-only-active").addEventListener("change", runSearch);
  document.getElementById("search-only-discounted").addEventListener("change", runSearch);
  document.getElementById("search-only-loyalty").addEventListener("change", runSearch);

  document.getElementById("search-results").addEventListener("click", async (e) => {
    const addBtn = e.target.closest(".btn-add-quick");
    if (!addBtn || addBtn.disabled) return;
    addBtn.disabled = true;
    await addWatchlistItem({
      name_ru: addBtn.dataset.name,
      include_keywords: [addBtn.dataset.kw],
      exclude_keywords: [],
      preferred_unit: addBtn.dataset.unit || "kg",
      query_slugs: [],
    });
    addBtn.classList.add("added");
    addBtn.innerHTML = `${ICONS.check} Pridané`;
  });

  document.getElementById("targets-list").addEventListener("change", async (e) => {
    const inp = e.target.closest(".target-input");
    if (!inp) return;
    const targets = { ...(state.settings.price_targets || {}) };
    const val = parseFloat(inp.value);
    targets[inp.dataset.id] = Number.isFinite(val) && val > 0 ? val : null;
    await syncSettings({ price_targets: targets });
  });

  document.getElementById("tab-settings").addEventListener("change", async (e) => {
    if (e.target.classList.contains("cfg-store")) {
      const enabled = Array.from(document.querySelectorAll(".cfg-store:checked")).map((c) => c.value);
      await syncSettings({ enabled_stores: enabled });
    } else if (e.target.classList.contains("cfg-card")) {
      const cards = Array.from(document.querySelectorAll(".cfg-card:checked")).map((c) => c.value);
      await syncSettings({ owned_loyalty_cards: cards });
    }
  });

  document.getElementById("btn-refresh").addEventListener("click", triggerRefresh);
  const modal = document.getElementById("modal-add");
  document.getElementById("btn-add-item").addEventListener("click", () => modal.classList.remove("hidden"));
  document.getElementById("modal-close").addEventListener("click", () => modal.classList.add("hidden"));
  document.getElementById("modal-cancel").addEventListener("click", () => modal.classList.add("hidden"));
  document.getElementById("form-add-item").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const splitCsv = (s) => String(s || "").split(",").map((x) => x.trim()).filter(Boolean);
    await addWatchlistItem({
      name_ru: fd.get("name_ru"),
      include_keywords: splitCsv(fd.get("include_keywords")),
      exclude_keywords: splitCsv(fd.get("exclude_keywords")),
      query_slugs: splitCsv(fd.get("query_slugs")),
      preferred_unit: fd.get("preferred_unit"),
    });
    e.target.reset();
    modal.classList.add("hidden");
  });

  const lightbox = document.getElementById("modal-image");
  const lightboxImg = document.getElementById("lightbox-img");
  const lightboxCaption = document.getElementById("lightbox-caption");

  document.addEventListener("click", (e) => {
    const thumb = e.target.closest("img.thumb");
    if (!thumb) return;
    e.preventDefault();
    e.stopPropagation();
    lightboxImg.src = thumb.dataset.fullSrc || thumb.src;
    lightboxCaption.textContent = thumb.dataset.caption || thumb.alt || "";
    lightbox.classList.remove("hidden");
  });

  document.getElementById("lightbox-close").addEventListener("click", () => {
    lightbox.classList.add("hidden");
    lightboxImg.src = "";
  });
  lightbox.addEventListener("click", (e) => {
    if (e.target === lightbox) {
      lightbox.classList.add("hidden");
      lightboxImg.src = "";
    }
  });
  modal.addEventListener("click", (e) => {
    if (e.target === modal) modal.classList.add("hidden");
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) modal.classList.add("hidden");
    if (e.key === "Escape" && !lightbox.classList.contains("hidden")) {
      lightbox.classList.add("hidden");
      lightboxImg.src = "";
    }
  });

  window.addEventListener("online", updateOnlineStatus);
  window.addEventListener("offline", updateOnlineStatus);
}

// ---------- Onboarding ----------
const ONBOARDING_KEY = "sk_letaky_onboarded";

function initOnboarding() {
  const root = document.getElementById("onboarding");
  const track = document.getElementById("ob-track");
  const dots = [...document.querySelectorAll("#ob-dots span")];
  const next = document.getElementById("ob-next");
  const slides = [...track.querySelectorAll(".ob-slide")];
  let current = 0;

  const setCurrent = (idx) => {
    current = Math.max(0, Math.min(slides.length - 1, idx));
    dots.forEach((d, i) => d.classList.toggle("active", i === current));
    next.textContent = current === slides.length - 1 ? "Začať nakupovať" : "Ďalej";
  };
  const goTo = (idx) => {
    setCurrent(idx);
    track.scrollTo({ left: current * track.clientWidth, behavior: "smooth" });
  };
  const close = () => {
    root.classList.add("hidden");
    document.body.classList.remove("no-scroll");
    try { localStorage.setItem(ONBOARDING_KEY, "1"); } catch (e) {}
  };
  const open = () => {
    root.classList.remove("hidden");
    document.body.classList.add("no-scroll");
    track.scrollLeft = 0;
    setCurrent(0);
    next.focus();
  };

  let scrollTimer;
  track.addEventListener("scroll", () => {
    clearTimeout(scrollTimer);
    scrollTimer = setTimeout(() => setCurrent(Math.round(track.scrollLeft / track.clientWidth)), 60);
  });
  next.addEventListener("click", () => (current === slides.length - 1 ? close() : goTo(current + 1)));
  document.getElementById("ob-skip").addEventListener("click", close);
  document.getElementById("btn-show-onboarding")?.addEventListener("click", open);
  document.addEventListener("keydown", (e) => {
    if (root.classList.contains("hidden")) return;
    if (e.key === "Escape") close();
    else if (e.key === "ArrowRight") goTo(current + 1);
    else if (e.key === "ArrowLeft") goTo(current - 1);
  });

  let seen = false;
  try { seen = localStorage.getItem(ONBOARDING_KEY) === "1"; } catch (e) {}
  if (!seen) open();
}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("./sw.js").catch((err) => console.warn("SW register failed:", err));
}

updateThemeButton();
updateOnlineStatus();
bindEvents();
initOnboarding();
detectBackendAndLoad();
