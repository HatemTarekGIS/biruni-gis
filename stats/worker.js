// biruni-stats: anonymous visit and update-check counts for biruni-gis.com.
//
// Routes (zone biruni-gis.com, in front of the Pages site):
//   POST /api/hit              a home page visit (beacon); always 204
//   GET  /api/visitors.json    published aggregate (cache 900 s)
//   GET  /api/installs.json    published aggregate (cache 900 s)
//   GET  /api/ping             200 {"ok":true}, no database
//   GET|POST /api/check?v=..&e=..&n=d|dm   one program update check (sent by the program after a successful check); always 204
//   GET  /updates/manifest.json?v=..&e=..&n=d|dm   old programs only: passed to the origin untouched, then counted
// Cron (hourly): purge yesterday's scrambled codes, roll finished days, trim old rows, publish both documents.
//
// Never stored: IP address, user agent, referrer. Fails open: the origin answer never depends on the database.
// The "scrambled code" of a visitor is HMAC-SHA-256(secret STATS_KEY, day | kind | network), cut to 96 bits. STATS_KEY is a
// Worker secret: it is never in the database (nor in its Time Travel backups), so the codes cannot be turned back into
// addresses by whoever reads the database. Without the secret nothing is counted (and nothing fails). IPv6 is cut to its
// /64 before it is hashed. The test hooks (headers x-test-*, TEST_* variables) work only when the Worker is started with
// TEST AND the request reaches 127.0.0.1 or localhost.

const K = 5;                       // a city is published only when this many visitors came from it
const MAX_CHECKS_PER_CODE = 20;    // counted update checks per scrambled code per day (NAT cap)
const MAX_VERSIONS_PER_DAY = 30;
const SITE_ORIGIN = "https://biruni-gis.com";
const VISIT_KEEP_DAYS = 400;
const INSTALL_KEEP_DAYS = 800;
const DAILY_DAYS = 90;
const CACHE_SECONDS = 900;
const MAX_CITIES = 400;
const BOT_UA = /bot|crawl|spider|slurp|headless|lighthouse|pagespeed|preview|monitor|uptime|checker|scan|fetch|python|curl|wget|java\/|go-http|okhttp|libwww|httpclient|axios|node-|facebookexternalhit|embedly|whatsapp|telegram|discord|slack|ahrefs|semrush|phantom|puppeteer|playwright|selenium/i;

// ---- small helpers -------------------------------------------------------------------------------------------------
const pad = (n) => String(n).padStart(2, "0");

function utcDay(ms) {
  const d = new Date(ms);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

function addDays(day, delta) {
  const [y, m, d] = day.split("-").map(Number);
  return utcDay(Date.UTC(y, m - 1, d + delta));
}

function addMonths(month, delta) {
  const [y, m] = month.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}`;
}

function hex(buf) {
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

// control characters, bidi marks and zero-width characters out; one space between words; 64 characters at most
function cleanName(value) {
  let out = "";
  for (const ch of String(value ?? "")) {
    const c = ch.codePointAt(0);
    const bad = c < 0x20 || (c >= 0x7f && c <= 0x9f) || c === 0xad || c === 0x61c || (c >= 0x200b && c <= 0x200f) ||
      (c >= 0x2028 && c <= 0x202e) || (c >= 0x2060 && c <= 0x206f) || c === 0xfeff || c >= 0xfff0 && c <= 0xffff;
    out += bad ? " " : ch;
  }
  return Array.from(out.replace(/\s+/g, " ").trim()).slice(0, 64).join("");
}

function round1(value) {
  const n = Number.parseFloat(value);
  return Number.isFinite(n) ? Math.round(n * 10) / 10 : null;
}

function countryCode(value) {
  const c = String(value ?? "").toUpperCase();
  return /^[A-Z]{2}$/.test(c) && c !== "XX" ? c : "ZZ";   // XX, T1 (Tor), missing -> ZZ
}

// The test hooks need TEST in the environment AND a request that came to this computer.
function testMode(request, env) {
  if (!env.TEST) return false;
  try {
    const host = new URL(request.url).hostname;
    return host === "127.0.0.1" || host === "localhost";
  } catch (e) {
    return false;
  }
}

// What Cloudflare knows of the request. The test headers work only in test mode.
function placeOf(request, env) {
  const cf = request.cf || {};
  let country = cf.country, city = cf.city, region = cf.region, lat = cf.latitude, lon = cf.longitude;
  if (testMode(request, env)) {
    const h = request.headers;
    if (h.has("x-test-country")) country = h.get("x-test-country");
    if (h.has("x-test-city")) city = h.get("x-test-city");
    if (h.has("x-test-region")) region = h.get("x-test-region");
    if (h.has("x-test-lat")) lat = h.get("x-test-lat");
    if (h.has("x-test-lon")) lon = h.get("x-test-lon");
  }
  const name = cleanName(city);
  const reg = cleanName(region).replace(/\//g, " ");
  return {
    country: countryCode(country),
    city: name ? `${reg}/${name}`.slice(0, 130) : "",
    lat: round1(lat),
    lon: round1(lon),
  };
}

// A caller's network: IPv4 as it is, IPv6 cut to its /64 (one household or office can hold billions of addresses),
// IPv4 inside IPv6 as IPv4. "" when it cannot be read.
function maskIp(raw) {
  let s = String(raw || "").trim().toLowerCase();
  if (!s) return "";
  const pct = s.indexOf("%");
  if (pct >= 0) s = s.slice(0, pct);
  if (s.indexOf(":") < 0) {
    return /^\d{1,3}(\.\d{1,3}){3}$/.test(s) && s.split(".").every((n) => Number(n) <= 255) ? s : "";
  }
  const colon = s.lastIndexOf(":");
  if (s.indexOf(".", colon) >= 0) {
    const v4 = s.slice(colon + 1);
    if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(v4)) return "";
    const p = v4.split(".").map(Number);
    if (p.some((n) => n > 255)) return "";
    s = s.slice(0, colon + 1) + ((p[0] << 8) | p[1]).toString(16) + ":" + ((p[2] << 8) | p[3]).toString(16);
  }
  let groups;
  const dbl = s.indexOf("::");
  if (dbl >= 0) {
    if (s.indexOf("::", dbl + 1) >= 0) return "";
    const head = s.slice(0, dbl) ? s.slice(0, dbl).split(":") : [];
    const tail = s.slice(dbl + 2) ? s.slice(dbl + 2).split(":") : [];
    const fill = 8 - head.length - tail.length;
    if (fill < 1) return "";
    groups = head.concat(new Array(fill).fill("0"), tail);
  } else {
    groups = s.split(":");
  }
  if (groups.length !== 8 || !groups.every((g) => /^[0-9a-f]{1,4}$/.test(g))) return "";
  const n = groups.map((g) => parseInt(g, 16));
  if (n.slice(0, 5).every((x) => x === 0) && n[5] === 0xffff) {
    return [n[6] >> 8, n[6] & 255, n[7] >> 8, n[7] & 255].join(".");
  }
  return "v6:" + groups.slice(0, 4).map((g) => g.padStart(4, "0")).join(":");
}

function ipOf(request, env) {
  const raw = testMode(request, env) && request.headers.has("x-test-ip")
    ? request.headers.get("x-test-ip")
    : request.headers.get("cf-connecting-ip") || "";
  return maskIp(raw);
}

// ---- the scrambled code ---------------------------------------------------------------------------------------------
let keyCache = { secret: "", key: null };

// 24 hex characters, or "" when the Worker has no secret STATS_KEY (then nothing is counted).
async function codeOf(env, day, kind, ip) {
  const secret = String(env.STATS_KEY || "");
  if (!secret) return "";
  if (keyCache.secret !== secret) {
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    keyCache = { secret, key };
  }
  const sig = await crypto.subtle.sign("HMAC", keyCache.key, new TextEncoder().encode(`${day}|${kind}|${ip}`));
  return hex(sig).slice(0, 24);
}

// ---- counting -------------------------------------------------------------------------------------------------------
async function countVisit(request, env) {
  const ip = ipOf(request, env);
  if (!ip) return;
  const day = utcDay(Date.now());
  const h = await codeOf(env, day, "v", ip);
  if (!h) return;
  const first = await env.DB.prepare("INSERT OR IGNORE INTO seen(day, kind, h, n) VALUES(?1, 'v', ?2, 1)").bind(day, h).run();
  if (!first.meta.changes) return;   // a repeat today: nothing else is written
  const p = placeOf(request, env);
  const stmts = [
    env.DB.prepare(
      "INSERT INTO visits(day, country, city, n) VALUES(?1, ?2, ?3, 1) ON CONFLICT(day, country, city) DO UPDATE SET n = n + 1",
    ).bind(day, p.country, p.city),
  ];
  if (p.city && p.lat !== null && p.lon !== null) {
    stmts.push(
      env.DB.prepare("INSERT OR IGNORE INTO places(country, city, lat, lon) VALUES(?1, ?2, ?3, ?4)").bind(p.country, p.city, p.lat, p.lon),
    );
  }
  await env.DB.batch(stmts);
}

function validCheck(url) {
  const v = url.searchParams.get("v") || "";
  const n = url.searchParams.get("n") || "";
  if (!/^\d{1,2}\.\d{1,3}\.\d{1,3}$/.test(v)) return null;
  if (n !== "d" && n !== "dm") return null;
  const m = /^\d\.\d{1,2}/.exec(url.searchParams.get("e") || "");
  return { version: v, engine: m ? m[0] : "", month: n === "dm" };
}

async function countInstall(request, env, chk) {
  const ip = ipOf(request, env);
  if (!ip) return;
  const day = utcDay(Date.now());
  const h = await codeOf(env, day, "i", ip);
  if (!h) return;
  const first = await env.DB
    .prepare("INSERT INTO seen(day, kind, h, n) VALUES(?1, 'i', ?2, 1) ON CONFLICT(day, kind, h) DO UPDATE SET n = n + 1 WHERE n < ?3")
    .bind(day, h, MAX_CHECKS_PER_CODE)
    .run();
  if (!first.meta.changes) return;   // this code already made its share of checks today
  const { country } = placeOf(request, env);
  // One statement decides the version label and counts, so two checks at the same moment cannot both squeeze in
  // a 31st version: a version not yet seen in this period is counted as "other" once MAX_VERSIONS_PER_DAY are there.
  const up = (period, key) =>
    env.DB
      .prepare(
        "INSERT INTO installs(day, period, version, engine, country, n) " +
          "SELECT ?1, ?2, CASE WHEN EXISTS (SELECT 1 FROM installs WHERE day = ?1 AND period = ?2 AND version = ?3) " +
          "OR (SELECT COUNT(DISTINCT version) FROM installs WHERE day = ?1 AND period = ?2) < ?6 THEN ?3 ELSE 'other' END, ?4, ?5, 1 " +
          "WHERE true ON CONFLICT(day, period, version, engine, country) DO UPDATE SET n = n + 1",
      )
      .bind(key, period, chk.version, chk.engine, country, MAX_VERSIONS_PER_DAY);
  const stmts = [up("d", day)];
  if (chk.month) stmts.push(up("m", day.slice(0, 7)));
  await env.DB.batch(stmts);
}

// ---- published documents --------------------------------------------------------------------------------------------
async function visitorPeriod(env, where, binds) {
  const totals = await env.DB
    .prepare(`SELECT country, SUM(n) AS n FROM (${where.rows}) GROUP BY country ORDER BY n DESC`)
    .bind(...binds)
    .all();
  const cities = await env.DB
    .prepare(
      `SELECT u.country AS country, u.city AS city, SUM(u.n) AS n, p.lat AS lat, p.lon AS lon FROM (${where.rows}) u ` +
        "LEFT JOIN places p ON p.country = u.country AND p.city = u.city " +
        `WHERE u.city <> '' GROUP BY u.country, u.city HAVING SUM(u.n) >= ${K} ORDER BY n DESC LIMIT ${MAX_CITIES}`,
    )
    .bind(...binds)
    .all();
  // a country with fewer than 5 is published only inside ZZ (other or unknown), like installs.json
  const folded = {};
  for (const r of totals.results) folded[r.country] = (folded[r.country] || 0) + r.n;
  const countries = Object.entries(smallToOther(folded)).sort((a, b) => b[1] - a[1]);
  return {
    total: countries.reduce((s, r) => s + r[1], 0),
    countries,
    cities: cities.results
      .filter((r) => r.lat !== null && r.lon !== null)
      .map((r) => [r.city.slice(r.city.indexOf("/") + 1), r.country, r.lat, r.lon, r.n]),
  };
}

async function buildVisitors(env, now) {
  const today = utcDay(now);
  const rolled = (await env.DB.prepare("SELECT v FROM meta WHERE k = 'rolled'").first())?.v || "";
  const d30 = await visitorPeriod(env, { rows: "SELECT country, city, n FROM visits WHERE day >= ?1" }, [addDays(today, -29)]);
  const all = await visitorPeriod(
    env,
    { rows: "SELECT country, city, n FROM visits_total UNION ALL SELECT country, city, n FROM visits WHERE day > ?1" },
    [rolled],
  );
  return { updated: new Date(now).toISOString(), k: K, periods: { d30, all } };
}

function tally(map, key, n) {
  map[key] = (map[key] || 0) + n;
}

async function buildInstalls(env, now) {
  const today = utcDay(now);
  const daily = new Map();
  const dayRows = await env.DB
    .prepare("SELECT day, version, country, SUM(n) AS n FROM installs WHERE period = 'd' AND day >= ?1 GROUP BY day, version, country ORDER BY day")
    .bind(addDays(today, -(DAILY_DAYS - 1)))
    .all();
  for (const r of dayRows.results) {
    const e = daily.get(r.day) || { day: r.day, total: 0, versions: {}, countries: {} };
    e.total += r.n;
    tally(e.versions, r.version, r.n);
    tally(e.countries, r.country, r.n);
    daily.set(r.day, e);
  }
  const monthly = new Map();
  const monRows = await env.DB
    .prepare("SELECT day AS month, version, country, SUM(n) AS n FROM installs WHERE period = 'm' GROUP BY day, version, country ORDER BY day")
    .all();
  for (const r of monRows.results) {
    const e = monthly.get(r.month) || { month: r.month, total: 0, versions: {}, countries: {} };
    e.total += r.n;
    tally(e.versions, r.version, r.n);
    tally(e.countries, r.country, r.n);
    monthly.set(r.month, e);
  }
  for (const e of [...daily.values(), ...monthly.values()]) e.countries = smallToOther(e.countries);
  return { updated: new Date(now).toISOString(), daily: [...daily.values()], monthly: [...monthly.values()] };
}

// A country with fewer than 5 copies could point at one person: published only inside "ZZ" (other or unknown).
const MIN_COUNTRY = 5;
function smallToOther(countries) {
  const out = {};
  let rest = 0;
  for (const [k, n] of Object.entries(countries)) {
    if (k !== "ZZ" && n >= MIN_COUNTRY) out[k] = n;
    else rest += n;
  }
  if (rest) out.ZZ = rest;
  return out;
}

// Installer downloads from the GitHub releases (all releases, .exe assets only). Any failure keeps the last numbers.
const GH_RELEASES = "https://api.github.com/repos/HatemTarekGIS/biruni-gis/releases?per_page=100";
async function githubDownloads(env, now) {
  try {
    const r = await fetch(GH_RELEASES, { headers: { "User-Agent": "biruni-stats", Accept: "application/vnd.github+json" } });
    if (!r.ok) return null;
    const rel = await r.json();
    if (!Array.isArray(rel)) return null;
    const releases = [];
    let total = 0;
    for (const x of rel) {
      let n = 0;
      for (const a of x.assets || []) if (/\.exe$/i.test(a.name || "")) n += a.download_count | 0;
      total += n;
      releases.push({ tag: String(x.tag_name || "").slice(0, 40), n });
    }
    return { total, releases, checked: new Date(now).toISOString() };
  } catch (e) {
    return null;
  }
}

async function previousDownloads(env) {
  try {
    const row = await env.DB.prepare("SELECT json FROM published WHERE name = 'installs'").first();
    return row && row.json ? JSON.parse(row.json).downloads || null : null;
  } catch (e) {
    return null;
  }
}

async function runCron(env, now = Date.now()) {
  const today = utcDay(now);
  // 1. the scrambled codes of earlier days (they live at most about a day). The salt table is no longer written
  //    (the key is the Worker secret STATS_KEY): whatever an older version left in it goes now.
  await env.DB.batch([
    env.DB.prepare("DELETE FROM seen WHERE day < ?1").bind(today),
    env.DB.prepare("DELETE FROM salt"),
  ]);
  // 2. finished days into the all-time totals, in one transaction with the marker
  const rolled = (await env.DB.prepare("SELECT v FROM meta WHERE k = 'rolled'").first())?.v || "";
  const last = await env.DB.prepare("SELECT MAX(day) AS d FROM visits WHERE day > ?1 AND day < ?2").bind(rolled, today).first();
  if (last && last.d) {
    await env.DB.batch([
      env.DB
        .prepare(
          "INSERT INTO visits_total(country, city, n) SELECT country, city, SUM(n) FROM visits WHERE day > ?1 AND day < ?2 " +
            "GROUP BY country, city ON CONFLICT(country, city) DO UPDATE SET n = n + excluded.n",
        )
        .bind(rolled, today),
      env.DB.prepare("INSERT INTO meta(k, v) VALUES('rolled', ?1) ON CONFLICT(k) DO UPDATE SET v = excluded.v").bind(addDays(today, -1)),
    ]);
  }
  // 3. old rows (the totals and the monthly counts stay)
  await env.DB.batch([
    env.DB.prepare("DELETE FROM visits WHERE day < ?1 AND day <= (SELECT COALESCE(v, '') FROM meta WHERE k = 'rolled')").bind(addDays(today, -VISIT_KEEP_DAYS)),
    env.DB.prepare("DELETE FROM installs WHERE period = 'd' AND day < ?1").bind(addDays(today, -INSTALL_KEEP_DAYS)),
    env.DB.prepare("DELETE FROM installs WHERE period = 'm' AND day < ?1").bind(addMonths(today.slice(0, 7), -Math.round(INSTALL_KEEP_DAYS / 30))),
  ]);
  // 4. the two public documents
  const stamp = new Date(now).toISOString();
  const docs = [
    ["visitors", await buildVisitors(env, now)],
    ["installs", { ...(await buildInstalls(env, now)), downloads: (await githubDownloads(env, now)) || (await previousDownloads(env)) }],
  ];
  await env.DB.batch(
    docs.map(([name, doc]) =>
      env.DB
        .prepare("INSERT INTO published(name, json, updated) VALUES(?1, ?2, ?3) ON CONFLICT(name) DO UPDATE SET json = excluded.json, updated = excluded.updated")
        .bind(name, JSON.stringify(doc), stamp),
    ),
  );
}

// ---- requests -------------------------------------------------------------------------------------------------------
const JSON_HEADERS = {
  "Content-Type": "application/json",
  "Cache-Control": `public, max-age=${CACHE_SECONDS}`,
  "X-Content-Type-Options": "nosniff",
};

async function servePublished(request, env, ctx, name) {
  const cache = testMode(request, env) ? null : caches.default;
  const key = new Request(new URL(`/api/${name}.json`, request.url).toString());
  if (cache) {
    const hit = await cache.match(key);
    if (hit) return hit;
  }
  try {
    const row = await env.DB.prepare("SELECT json FROM published WHERE name = ?1").bind(name).first();
    if (row && row.json) {
      const res = new Response(row.json, { status: 200, headers: JSON_HEADERS });
      if (cache) ctx.waitUntil(cache.put(key, res.clone()).catch(() => {}));
      return res;
    }
  } catch (e) {
    // fall through: the map hides itself on 503
  }
  return new Response("{}", { status: 503, headers: { "Content-Type": "application/json", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" } });
}

async function handleHit(request, env, ctx) {
  const done = () => new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  if (request.method !== "POST") {
    return new Response(null, { status: 405, headers: { Allow: "POST", "Cache-Control": "no-store" } });
  }
  const origin = request.headers.get("origin");
  const want = testMode(request, env) && env.TEST_SITE_ORIGIN ? env.TEST_SITE_ORIGIN : SITE_ORIGIN;
  if (origin !== want) return done();
  const site = request.headers.get("sec-fetch-site");
  if (site !== null && site !== "same-origin") return done();
  const ua = request.headers.get("user-agent") || "";
  if (!ua || BOT_UA.test(ua)) return done();
  ctx.waitUntil(countVisit(request, env).catch(() => {}));
  return done();
}

// The program's own check report: GET or POST with the same query as the old manifest request. Always 204; counting
// happens afterwards and can only fail silently.
async function handleCheck(request, env, ctx) {
  const done = () => new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  if (request.method !== "GET" && request.method !== "POST") {
    return new Response(null, { status: 405, headers: { Allow: "GET, POST", "Cache-Control": "no-store" } });
  }
  try {
    const chk = validCheck(new URL(request.url));
    if (chk) ctx.waitUntil(countInstall(request, env, chk).catch(() => {}));
  } catch (e) {
    // never let counting touch the answer
  }
  return done();
}

// Old programs (before they report on /api/check) still carry the counting query on the manifest request. The origin's
// answer is returned untouched; counting happens afterwards and can only fail silently.
async function handleManifest(request, env, ctx) {
  ctx.passThroughOnException();
  let res;
  if (testMode(request, env) && env.TEST_ORIGIN) {
    const u = new URL(request.url);
    res = await fetch(new Request(env.TEST_ORIGIN + u.pathname + u.search, request));
  } else {
    res = await fetch(request);
  }
  try {
    const url = new URL(request.url);
    if (res.status === 200 && request.method === "GET" && url.pathname === "/updates/manifest.json") {
      const chk = validCheck(url);
      if (chk) ctx.waitUntil(countInstall(request, env, chk).catch(() => {}));
    }
  } catch (e) {
    // never let counting touch the answer
  }
  return res;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;
    if (path.startsWith("/updates/")) return handleManifest(request, env, ctx);
    if (path === "/api/hit") return handleHit(request, env, ctx);
    if (path === "/api/check") return handleCheck(request, env, ctx);
    if (path === "/api/ping" && (request.method === "GET" || request.method === "HEAD")) {
      return new Response('{"ok":true}', { status: 200, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
    }
    if ((path === "/api/visitors.json" || path === "/api/installs.json") && (request.method === "GET" || request.method === "HEAD")) {
      return servePublished(request, env, ctx, path === "/api/visitors.json" ? "visitors" : "installs");
    }
    return new Response("{}", { status: 404, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  },

  async scheduled(event, env, ctx) {
    ctx.waitUntil(runCron(env));
  },
};
