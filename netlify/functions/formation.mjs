// Netlify Function: Wagenreihung über den API-Key der Webseite holen.
// Nur nötig, wenn Besucher OHNE eigenen Key die echte Wagenreihung sehen sollen.
// Key in Netlify unter Site configuration → Environment variables als FORMATION_API_KEY eintragen.
// Ohne Key antwortet die Function mit {noKey: true} und die Tafel zeigt Beispiel-Reihungen.
const API = "https://api.opentransportdata.swiss/formation/v1/formations_stop_based";
const EVU_BY_OPERATOR = { SBB: "SBBP", THURBO: "THURBO", SOB: "SOB", BLS: "BLSP", TPF: "TPF", ZB: "ZB", RHB: "RhB" };

const json = (data, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=120" },
});
const normName = n => { n = String(n || "").trim().toLowerCase(); for (const s of [" hb", " hauptbahnhof"]) if (n.endsWith(s)) n = n.slice(0, -s.length); return n; };
const stopPoint = st => (st.scheduledStop || {}).stopPoint || {};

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
  for (const st of stops) if (((st.formationShort || {}).formationShortString || "").includes("@")) return st;
  return stops[0];
}

export default async (req) => {
  const key = (process.env.FORMATION_API_KEY || "").trim();
  if (!key) return json({ noKey: true });
  const q = new URL(req.url).searchParams;
  const train = String(q.get("train") || "").replace(/^0+/, "");
  const date = String(q.get("date") || "");
  if (!/^\d{1,6}$/.test(train) || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return json({ error: "train/date fehlt" }, 400);
  const evus = [];
  const first = EVU_BY_OPERATOR[String(q.get("operator") || "").toUpperCase()];
  if (first) evus.push(first);
  for (const e of ["SBBP", "THURBO", "SOB", "BLSP"]) if (!evus.includes(e)) evus.push(e);
  for (const evu of evus) {
    const r = await fetch(`${API}?evu=${evu}&operationDate=${date}&trainNumber=${train}`, { headers: { Authorization: "Bearer " + key } });
    if (!r.ok) continue;
    const data = await r.json().catch(() => null);
    const stops = (data && data.formationsAtScheduledStops) || [];
    if (!stops.length) continue;
    const pick = findStop(stops, q.get("stop"), q.get("uic"));
    const short = (pick.formationShort || {}).formationShortString;
    if (!short) continue;
    const sched = pick.scheduledStop || {};
    return json({ evu, stop: (sched.stopPoint || {}).name, track: sched.track, short, example: false });
  }
  return json({ notFound: true });
};
