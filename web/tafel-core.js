/* Werkstatt-Abfahrtstafel, statische Version (ohne Python).
 * Gemeinsamer Teil für Tafel (index.html) und Einstellungen (einstellungen.html):
 *   - Einstellungen im Browser speichern (localStorage)
 *   - Daten direkt von transport.opendata.ch und opentransportdata.swiss holen (beide erlauben CORS)
 *   - Demo-Daten, damit man alles ohne Internet ausprobieren kann (?demo=1)
 */
(function () {
  "use strict";
  const STORE = "abfahrtstafel.settings.v1";
  const API = "https://transport.opendata.ch/v1/";
  const FORMATION_API = "https://api.opentransportdata.swiss/formation/v1/formations_stop_based";

  const DEFAULTS = {
    station: "Winterthur",
    stationId: "8506000",
    title: "",
    transport: ["train"],             // Verkehrsmittel der grossen Tafel: train, tram, bus, ship, cableway
    filter: {
      fern: true, regio: true, sbahn: true,   // Zugarten
      include: "",                            // nur Abfahrten, deren Ziel/Via eines dieser Wörter enthält (Komma getrennt)
      exclude: "",                            // Abfahrten mit diesen Zielen ausblenden
      platforms: "",                          // nur diese Gleise/Kanten, z.B. "3, 4, 5"
      hideCancelled: false,
    },
    layout: "list",                   // list | columns | pages
    page_seconds: 10,
    rows: 0,                          // 0 = so viele wie Platz haben
    textScale: 100,                   // Prozent
    orientation: "auto",              // auto | landscape | portrait | rot90 | rot270
    bus_panel: true,
    bus_station: "Winterthur, Technikum",
    bus_stationId: "8580430",
    bus_title: "",
    bus_types: ["bus"],
    bus_lines: "",
    bus_size: 0,                      // Breite (Hochformat: Höhe) der Bus-Spalte in %, 0 = Standard; auf der Tafel mit dem Trennbalken ziehen                    // nur diese Linien, z.B. "1, 2, 5"
    departure_animation: "left",      // left | right | off
    footer: true,
    stoerung: "",
    glance_seconds: 15,
    formation_key: "",                // eigener API-Key von opentransportdata.swiss (bleibt in diesem Browser)
    formation_proxy: true,            // ohne eigenen Key: Netlify-Function /api/formation probieren
    formation_order: "a_left",
    card_reader: true,                // USB-Leser, der wie eine Tastatur tippt
    cards: {},                        // UID -> {name, from, to, via: []}
    quick_destinations: ["Zürich HB", "Zürich Flughafen", "St. Gallen", "Schaffhausen", "Frauenfeld", "Bern"],
    demo: false,
  };

  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function merge(base, over) {
    const out = clone(base);
    for (const k of Object.keys(over || {})) {
      const v = over[k];
      if (v && typeof v === "object" && !Array.isArray(v) && out[k] && typeof out[k] === "object" && !Array.isArray(out[k]) && k !== "cards") {
        out[k] = Object.assign(out[k], v);
      } else if (v !== undefined) out[k] = v;
    }
    return out;
  }
  function load() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) { saved = {}; }
    return merge(DEFAULTS, saved);
  }
  function save(s) {
    localStorage.setItem(STORE, JSON.stringify(s));
    try { window.dispatchEvent(new CustomEvent("tafel-settings", { detail: s })); } catch (e) { }
  }

  // Einstellungen als Link weitergeben (z.B. vom Laptop auf den Pi): #cfg=<base64url JSON>
  function b64e(str) { return btoa(unescape(encodeURIComponent(str))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
  function b64d(str) { str = str.replace(/-/g, "+").replace(/_/g, "/"); while (str.length % 4) str += "="; return decodeURIComponent(escape(atob(str))); }
  function exportLink(s, withKey) {
    const c = clone(s);
    if (!withKey) delete c.formation_key;
    delete c.demo;
    return location.origin + location.pathname.replace(/[^/]*$/, "") + "#cfg=" + b64e(JSON.stringify(c));
  }
  function importFromHash() {
    const m = location.hash.match(/cfg=([A-Za-z0-9_-]+)/);
    if (!m) return false;
    try {
      const incoming = JSON.parse(b64d(m[1]));
      const cur = load();
      // eigener Key bleibt erhalten, wenn der Link keinen mitbringt
      if (!incoming.formation_key && cur.formation_key) incoming.formation_key = cur.formation_key;
      save(merge(DEFAULTS, incoming));
      history.replaceState(null, "", location.pathname + location.search);
      return true;
    } catch (e) { return false; }
  }

  /* ------------------------------------------------------------ Hilfen */
  function normCode(code) { return String(code || "").trim().toUpperCase().replace(/[:\s-]/g, ""); }
  function viaList(v) {
    if (Array.isArray(v)) return v.map(x => String(x).trim()).filter(Boolean).slice(0, 5);
    return String(v || "").split("|").map(x => x.trim()).filter(Boolean).slice(0, 5);
  }
  function isDemo(s) {
    const p = new URLSearchParams(location.search).get("demo");
    if (p !== null) return p !== "0";
    return !!(s && s.demo);
  }

  const cache = new Map();
  async function fetchJSON(url, opt, ttl) {
    const key = url + "|" + ((opt && opt.headers && opt.headers.Authorization) || "");
    const hit = cache.get(key);
    if (hit && Date.now() - hit.t < (ttl || 20) * 1000) return hit.d;
    const r = await fetch(url, opt);
    let d = null;
    try { d = await r.json(); } catch (e) { }
    if (!r.ok) { const err = new Error((d && (d.error || d.message)) || ("HTTP " + r.status)); err.status = r.status; throw err; }
    if (cache.size > 200) cache.clear();
    cache.set(key, { t: Date.now(), d });
    return d;
  }
  function qs(params) {
    const u = new URLSearchParams();
    for (const [k, v] of params) if (v !== undefined && v !== null && v !== "") u.append(k, v);
    return u.toString();
  }

  /* ------------------------------------------------------------ Fahrplan */
  async function stationboard(s, which) {
    const bus = which === "bus";
    if (isDemo(s)) return bus ? demoBus(s) : demoBoard(s);
    const name = bus ? s.bus_station : s.station;
    const id = bus ? s.bus_stationId : s.stationId;
    const types = (bus ? s.bus_types : s.transport) || [];
    const p = [[id ? "id" : "station", id || name], ["limit", bus ? 30 : 60]];
    types.forEach(t => p.push(["transportations[]", t]));
    return fetchJSON(API + "stationboard?" + qs(p), null, 25);
  }
  async function connections(s, from, to, via, limit) {
    if (isDemo(s)) return demoConnections(from, to, limit || 6);
    const p = [["from", from], ["to", to], ["limit", limit || 6]];
    viaList(via).forEach(v => p.push(["via[]", v]));
    return fetchJSON(API + "connections?" + qs(p), null, 30);
  }
  async function locations(s, query, type) {
    if (isDemo(s)) {
      const names = ["Winterthur", "Winterthur, Technikum", "Winterthur, Hauptbahnhof", "Zürich HB", "Zürich Flughafen", "Bern", "St. Gallen", "Schaffhausen", "Frauenfeld", "Wil SG"];
      const q = String(query || "").toLowerCase();
      return { stations: names.filter(n => n.toLowerCase().includes(q)).slice(0, 8).map((n, i) => ({ id: String(8506000 + i), name: n })) };
    }
    return fetchJSON(API + "locations?" + qs([["query", query], ["type", type || "station"]]), null, 3600);
  }

  /* ------------------------------------------------------------ Formation (Wagenreihung) */
  const EVU_BY_OPERATOR = { SBB: "SBBP", THURBO: "THURBO", SOB: "SOB", BLS: "BLSP", TPF: "TPF", ZB: "ZB", RHB: "RhB" };
  function normName(n) { n = String(n || "").trim().toLowerCase(); for (const suf of [" hb", " hauptbahnhof"]) if (n.endsWith(suf)) n = n.slice(0, -suf.length); return n; }
  function stopPoint(st) { return ((st.scheduledStop || {}).stopPoint) || {}; }
  function findStop(stops, stop, uic) {
    uic = String(uic || "").trim().replace(/^0+/, "");
    const s = normName(stop);
    if (uic) for (const st of stops) {
      const vals = Object.values(stopPoint(st)).filter(v => typeof v === "string" || typeof v === "number").map(v => String(v).trim().replace(/^0+/, ""));
      if (vals.some(v => v === uic || (v.length > uic.length && v.endsWith(uic) && v.length - uic.length <= 2))) return st;
    }
    if (s) {
      for (const st of stops) if (normName(stopPoint(st).name) === s) return st;
      for (const st of stops) if (normName(stopPoint(st).name).startsWith(s + " ")) return st;
    }
    for (const st of stops) if ((((st.formationShort || {}).formationShortString) || "").includes("@")) return st;
    return stops[0];
  }
  const EXAMPLE_FORMATIONS = {
    IC: "@A,F,F@B,[(LK,1:1#BHP;BZ;NF,1:2#NF@C,1:3#NF,2:4#NF@D,2:5#NF@E,2:6#NF,2:7#NF@F,>2:8#NF,FA):9#VH;NF]@G,F,F@H,F,F",
    EC: "@A,F@B,[(1:1,1:2@C,12:3#BHP,WR:4@D,2:5#VH,2:6#KW@E,2:7,2:8#VH)]@F,F,F@G,F,F@H,F",
    IR: "@A,F,F@B,F,F,[(2#KW;FZ;NF@C,2#BHP;KW;NF@D,12#BZ;NF,1#VH;BZ;NF@E,2#NF,2)#VH;NF]@F,F,F@G,F,F@H,F,F",
    RE: "@A,F,F@B,F,F,[(2#NF@C,2#VH;KW;NF,2#BHP;NF@D,1)#NF],F@E,F@F,F,F,F",
    S: "@A,F,F@B,F,F,[(2#NF@C,12#NF@D,2#VH;KW;NF,2#BHP;NF@E,12#NF,2)#NF]@F,F,F@G,F,F@H,F,F,F",
  };
  function exampleFormation(category, stop, reason) {
    let cat = String(category || "").toUpperCase();
    if (["ICE", "ICN", "TGV", "RJX", "RJ", "EN", "NJ"].includes(cat)) cat = "EC";
    const short = EXAMPLE_FORMATIONS[cat] || EXAMPLE_FORMATIONS[cat.startsWith("S") ? "S" : "RE"];
    return { evu: "", stop, track: "", short, example: true, reason };
  }
  let proxyMissing = false;
  async function formation(s, q) {
    const train = String(q.train || "").replace(/^0+/, "");
    if (isDemo(s)) return exampleFormation(q.category, q.stop, "Demo-Modus");
    const key = String(s.formation_key || "").trim();
    if (!key) {
      // Ohne eigenen Key: Netlify-Function fragen (falls auf der Seite ein Key hinterlegt ist)
      if (s.formation_proxy && !proxyMissing && location.protocol.startsWith("http")) {
        try {
          const f = await fetchJSON("/api/formation?" + qs(Object.entries(q)), null, 300);
          if (f && f.short) return f;
          if (f && f.noKey) proxyMissing = true;
          if (f && f.notFound) return exampleFormation(q.category, q.stop, "keine Daten (Zug nicht gefunden)");
        } catch (e) { if (e.status === 404 || e.status === 405) proxyMissing = true; }
      }
      return exampleFormation(q.category, q.stop, "kein API-Key (Einstellungen → Zugdetails)");
    }
    if (!train) return exampleFormation(q.category, q.stop, "Zugnummer unbekannt");
    const evus = [];
    const first = EVU_BY_OPERATOR[String(q.operator || "").toUpperCase()];
    if (first) evus.push(first);
    for (const e of ["SBBP", "THURBO", "SOB", "BLSP"]) if (!evus.includes(e)) evus.push(e);
    let lastErr = null;
    for (const evu of evus) {
      let data;
      try {
        data = await fetchJSON(FORMATION_API + "?" + qs([["evu", evu], ["operationDate", q.date], ["trainNumber", train]]),
          { headers: { Authorization: "Bearer " + key } }, 300);
      } catch (e) {
        lastErr = e.message;
        if (e.status === 401 || e.status === 403) return exampleFormation(q.category, q.stop, "API-Key wird abgelehnt (" + e.message + ")");
        continue;
      }
      const stops = (data && data.formationsAtScheduledStops) || [];
      if (!stops.length) continue;
      const pick = findStop(stops, q.stop, q.uic);
      const sched = pick.scheduledStop || {};
      const short = (pick.formationShort || {}).formationShortString;
      if (!short) continue;
      return { evu, stop: (sched.stopPoint || {}).name, track: sched.track, short, example: false };
    }
    return exampleFormation(q.category, q.stop, "keine Daten (" + (lastErr || "Zug nicht gefunden") + ")");
  }
  // Key testen (für die Einstellungsseite)
  async function testKey(key) {
    const d = new Date();
    const date = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
    const r = await fetch(FORMATION_API + "?" + qs([["evu", "SBBP"], ["operationDate", date], ["trainNumber", "1"]]),
      { headers: { Authorization: "Bearer " + key } });
    if (r.status === 401 || r.status === 403) return { ok: false, msg: "Key wird abgelehnt (HTTP " + r.status + ")" };
    return { ok: true, msg: "Key funktioniert (HTTP " + r.status + ")" };
  }

  /* ------------------------------------------------------------ Karten */
  function findCard(s, code) {
    const n = normCode(code);
    const cards = s.cards || {};
    for (const k of Object.keys(cards)) if (normCode(k) === n) return Object.assign({ code: k }, cards[k]);
    // Handy-Ausweis (karte.html): "TAFEL" + Hex von "Von>Nach|Name|Via"
    if (n.startsWith("TAFEL") && n.length > 7) {
      try {
        const hex = n.slice(5);
        const bytes = new Uint8Array(hex.match(/../g).map(h => parseInt(h, 16)));
        const parts = new TextDecoder().decode(bytes).split("|");
        const [a, b] = parts[0].split(">");
        if (a && b) return { from: a.trim(), to: b.trim(), name: (parts[1] || "").trim(), via: viaList(parts[2] || "") };
      } catch (e) { }
    }
    const raw = String(code || "").trim();
    if (/^tafel:/i.test(raw)) {
      let body = raw.slice(6), name = "";
      if (body.includes("|")) [body, name] = body.split("|", 2);
      if (body.includes(">")) { const [a, b] = body.split(">", 2); return { from: a.trim(), to: b.trim(), name: name.trim() }; }
    }
    return null;
  }

  /* ------------------------------------------------------------ Demo-Daten */
  function rng(seed) { let x = seed >>> 0 || 1; return () => { x ^= x << 13; x >>>= 0; x ^= x >> 17; x ^= x << 5; x >>>= 0; return x / 4294967296; }; }
  const pick = (r, a) => a[Math.floor(r() * a.length)];
  function iso(ts) { return new Date(ts * 1000).toISOString(); }
  const DEMO_LINES = [
    ["IC", "1", "St. Gallen", ["Wil SG", "Uzwil", "Flawil", "Gossau SG"], "5", "SBB"],
    ["S", "12", "Brugg AG", ["Effretikon", "Stettbach", "Zürich Stadelhofen"], "3", "SBB"],
    ["IR", "75", "Konstanz", ["Frauenfeld", "Weinfelden", "Kreuzlingen"], "6", "THURBO"],
    ["IC", "5", "Lausanne", ["Zürich Flughafen", "Zürich HB", "Biel/Bienne"], "4", "SBB"],
    ["S", "33", "Schaffhausen", ["Hettlingen", "Henggart", "Andelfingen"], "8", "SBB"],
    ["S", "41", "Bülach", ["Töss", "Wülflingen", "Pfungen"], "9", "THURBO"],
    ["EC", "", "München Hbf", ["St. Gallen", "Lindau-Reutin", "Memmingen"], "5", "SBB"],
    ["S", "7", "Rapperswil SG", ["Effretikon", "Zürich HB", "Meilen"], "7", "SBB"],
    ["RE", "48", "Wil SG", ["Elgg", "Aadorf", "Eschlikon"], "2", "THURBO"],
    ["S", "11", "Aarau", ["Kemptthal", "Effretikon", "Zürich HB"], "3", "SBB"],
    ["IR", "36", "Basel SBB", ["Zürich Flughafen", "Zürich HB", "Brugg AG"], "4", "SBB"],
    ["S", "35", "Wil SG", ["Räterschen", "Elgg", "Aadorf"], "1", "THURBO"],
  ];
  const DEMO_BUSES = [["1", "Winterthur, Oberwinterthur"], ["1", "Winterthur, Töss"], ["2", "Winterthur, Seen"], ["2", "Winterthur, Wülflingen"],
    ["3", "Winterthur, Rosenberg"], ["3", "Winterthur, Oberseen"], ["5", "Winterthur, Technorama"], ["7", "Elsau, Melcher"], ["4", "Winterthur, Archstrasse/HB"]];
  function demoBoard(s) {
    const r = rng(Math.floor(Date.now() / 3600000));
    const now = Math.floor(Date.now() / 60000) * 60;
    const out = [];
    let t = now - 60;
    for (let i = 0; i < 36; i++) {
      const [cat, num, dest, via, pl, op] = DEMO_LINES[i % DEMO_LINES.length];
      t += pick(r, [60, 120, 120, 180, 240]);
      const delay = pick(r, [0, 0, 0, 0, 1, 2, 3, 5, 7]);
      const newpl = r() > 0.08 ? pl : String(+pl + 1);
      const cancelled = i === 3;
      let info = "";
      if (cancelled) info = `Nach ${dest}: Ersatz mit dem nächsten Zug, umsteigen in Zürich HB`;
      const nr = ["IC", "IR", "EC"].includes(cat) ? String(700 + 2 * i) : String(18000 + 100 * (+num || 0) + i);
      const passList = [{ station: { name: s.station || "Winterthur" }, departureTimestamp: t }]
        .concat(via.map((n, k) => ({ station: { name: n }, arrivalTimestamp: t + 300 * (k + 1) })))
        .concat([{ station: { name: dest }, arrivalTimestamp: t + 300 * (via.length + 1) }]);
      out.push({
        stop: { departure: iso(t), departureTimestamp: t, delay, platform: pl, prognosis: { platform: newpl !== pl ? newpl : null } },
        name: nr, category: cat, number: num, operator: op, to: dest, passList, cancelled, info,
      });
    }
    return { station: { name: (s.station || "Winterthur") + "" }, stationboard: out };
  }
  function demoBus(s) {
    const r = rng(Math.floor(Date.now() / 3600000) + 7);
    const now = Math.floor(Date.now() / 60000) * 60;
    const out = [];
    let t = now - 60;
    for (let i = 0; i < 24; i++) {
      const [num, dest] = DEMO_BUSES[i % DEMO_BUSES.length];
      t += pick(r, [60, 60, 120, 180]);
      out.push({ stop: { departure: iso(t), departureTimestamp: t, delay: pick(r, [0, 0, 0, 1, 1, 2, 3, 4]), platform: "", prognosis: {} },
        name: "B " + num, category: "B", number: num, operator: "SW", to: dest });
    }
    return { station: { name: s.bus_station || "Winterthur, Technikum" }, stationboard: out };
  }
  function demoConnections(from, to, limit) {
    const r = rng(Math.floor(Date.now() / 3600000));
    const now = Math.floor(Date.now() / 60000) * 60;
    const conns = [];
    for (let i = 0; i < limit; i++) {
      const dep = now + 240 + i * 1800, d1 = pick(r, [0, 0, 3, 6]);
      const mid = to !== "Zürich HB" ? "Zürich HB" : "Effretikon";
      const a1 = dep + 22 * 60, d2 = dep + 32 * 60, arr = d2 + 56 * 60;
      const pl = st => st.map(([n, a, d, dl]) => ({ station: { name: n }, arrivalTimestamp: a, departureTimestamp: d, delay: dl, platform: "" }));
      const c2 = pick(r, [1, 2, 3]);
      const sec1 = { journey: { name: "IC 5 7" + (10 + i), category: "IC", number: "5", operator: "SBB", to: "Lausanne", capacity1st: 1, capacity2nd: c2,
        passList: pl([[from, null, dep, d1], ["Zürich Flughafen", dep + 720, dep + 840, d1], [mid, a1, null, Math.max(0, d1 - 1)]]) }, walk: null,
        departure: { station: { name: from }, departureTimestamp: dep, delay: d1, platform: "4", prognosis: { platform: null } },
        arrival: { station: { name: mid }, arrivalTimestamp: a1, delay: Math.max(0, d1 - 1), platform: "33" } };
      const sec2 = { journey: { name: "IC 1 7" + (20 + i), category: "IC", number: "1", operator: "SBB", to: "Genève-Aéroport", capacity1st: 2, capacity2nd: pick(r, [2, 3]),
        passList: pl([[mid, null, d2, 0], ["Aarau", d2 + 1500, d2 + 1560, 2], ["Olten", d2 + 2040, d2 + 2160, 2], [to, arr, null, 1]]) }, walk: null,
        departure: { station: { name: mid }, departureTimestamp: d2, delay: 0, platform: "31", prognosis: { platform: null } },
        arrival: { station: { name: to }, arrivalTimestamp: arr, delay: 1, platform: "7" } };
      const dur = arr - dep;
      conns.push({ from: { station: { name: from }, departureTimestamp: dep, delay: d1, platform: "4", prognosis: { platform: null } },
        to: { station: { name: to }, arrivalTimestamp: arr, delay: 1, platform: "7" },
        duration: "00d0" + Math.floor(dur / 3600) + ":" + String(Math.floor(dur % 3600 / 60)).padStart(2, "0") + ":00",
        transfers: 1, products: ["IC 5", "IC 1"], capacity1st: 1, capacity2nd: c2, sections: [sec1, sec2] });
    }
    return { connections: conns };
  }

  window.Tafel = { DEFAULTS, load, save, merge, exportLink, importFromHash, normCode, viaList, isDemo,
    stationboard, connections, locations, formation, testKey, findCard };
})();
