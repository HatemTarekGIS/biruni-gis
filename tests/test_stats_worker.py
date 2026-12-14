r"""Tests for the statistics Worker (stats/worker.js, migrations, wrangler.toml, scripts/deploy_stats.ps1) and the
visitors map files of the site (docs/site/assets/world.svg, countries.json, visitors-map.js and .css, stats/index.html).

Everything is local: `wrangler dev --local` with a local D1 (migrations applied from stats/migrations), a small static
origin in place of the Pages site, the test hooks switched on by command-line variables only. Nothing is deployed and
the Cloudflare API is never called.

Run:  engine\bin\python-qgis.bat tests\test_stats_worker.py
"""
import hashlib
import hmac
import http.client
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
STATS = os.path.join(ROOT, "stats")
SITE = os.path.join(ROOT, "docs", "site")
DEPLOY_PS1 = os.path.join(ROOT, "scripts", "deploy_stats.ps1")
PINNED = json.load(open(os.path.join(STATS, "package.json"), encoding="utf-8"))["devDependencies"]["wrangler"]
WRANGLER = f"wrangler@{PINNED}"      # the exact version of the lock file, not whatever "4" means today
STATS_KEY = "test-stats-key-not-a-secret"
sys.path.insert(0, os.path.join(ROOT, "scripts"))

NODE = shutil.which("node") or next(
    (p for p in (r"C:\Program Files\nodejs\node.exe", r"C:\Program Files (x86)\nodejs\node.exe") if os.path.isfile(p)),
    "node",
)
NPX = shutil.which("npx.cmd") or shutil.which("npx") or next(
    (p for p in ("C:/Program Files/nodejs/npx.cmd", "C:/Program Files (x86)/nodejs/npx.cmd") if os.path.isfile(p)), "npx")
POWERSHELL = shutil.which("powershell") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("CLOUDFLARE")}
    env.update(CI="1", WRANGLER_SEND_METRICS="false", NO_COLOR="1", WRANGLER_SEND_ERROR_REPORTS="false")
    env["PATH"] = os.path.dirname(NODE) + os.pathsep + env.get("PATH", "")   # npx.cmd runs "node"
    return env


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


WORK = tempfile.mkdtemp(prefix="biruni-stats-")
TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def day_offset(n):
    return (datetime.now(timezone.utc) + timedelta(days=n)).strftime("%Y-%m-%d")


# ---- 1. what is in the repository ---------------------------------------------------------------------------------
toml = read(os.path.join(STATS, "wrangler.toml"))
check(not re.search(r"\bTEST\b", toml), "stats/wrangler.toml has no TEST variable (the test hooks are never deployed)")
check(re.search(r'database_id = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"', toml) is not None,
      "stats/wrangler.toml has the real database_id of the D1 database")
check("REMOVE THE SECOND ROUTE" in toml and "STATS_KEY" in toml and toml.index("REMOVE THE SECOND ROUTE") < toml.index('pattern = "biruni-gis.com/updates/manifest.json*"'),
      "stats/wrangler.toml explains, above the manifest route, when to remove it, and names the STATS_KEY secret")
pkg = json.load(open(os.path.join(STATS, "package.json"), encoding="utf-8"))
lock = json.load(open(os.path.join(STATS, "package-lock.json"), encoding="utf-8"))
check(re.fullmatch(r"\d+\.\d+\.\d+", PINNED) and lock["packages"]["node_modules/wrangler"]["version"] == PINNED
      and lock["packages"][""]["devDependencies"]["wrangler"] == PINNED
      and all(v.get("resolved", "https://registry.npmjs.org/").startswith("https://registry.npmjs.org/") for v in lock["packages"].values()),
      f"stats/package.json pins wrangler {PINNED} exactly and package-lock.json has it, from the npm registry")
check('pattern = "biruni-gis.com/api/*"' in toml and 'pattern = "biruni-gis.com/updates/manifest.json*"' in toml
      and toml.count('zone_name = "biruni-gis.com"') == 2, "both routes are in wrangler.toml, on the biruni-gis.com zone")
check('crons = ["15 * * * *"]' in toml and 'binding = "DB"' in toml and 'database_name = "biruni-stats"' in toml,
      "cron 15 * * * * and the D1 binding DB are in wrangler.toml")
check("workers_dev = false" in toml, "no workers.dev address")
sql = read(os.path.join(STATS, "migrations", "0001_init.sql"))
tables = re.findall(r"CREATE TABLE (\w+) \(", sql)
check(tables == ["salt", "seen", "visits", "visits_total", "places", "installs", "published", "meta"]
      and sql.count(") WITHOUT ROWID;") == 8 and "CREATE INDEX" not in sql.upper(),
      f"the migration creates the eight tables WITHOUT ROWID and no secondary index ({tables})")
src = read(os.path.join(STATS, "worker.js"))
check(not re.search(r"user-agent.*(INSERT|bind)", src, re.I) and "referer" not in src.lower(),
      "the Worker never stores a user agent or a referrer")


def deploy_run(tree, toml_text, with_env=False, dry=True, has_secret=True):
    """Run a copy of deploy_stats.ps1 next to a stats\\wrangler.toml with the given text. npm and npx are fakes that
    only report what they were asked (the script never reaches the real wrangler)."""
    folder = os.path.join(WORK, tree)
    os.makedirs(os.path.join(folder, "scripts"), exist_ok=True)
    os.makedirs(os.path.join(folder, "stats"), exist_ok=True)
    shutil.copy2(DEPLOY_PS1, os.path.join(folder, "scripts", "deploy_stats.ps1"))
    with open(os.path.join(folder, "stats", "wrangler.toml"), "w", encoding="utf-8", newline="\n") as f:
        f.write(toml_text)
    env = clean_env()
    if with_env:
        env.update(CLOUDFLARE_API_TOKEN="x", CLOUDFLARE_ACCOUNT_ID="y")
    fake = os.path.join(folder, "bin")
    os.makedirs(fake, exist_ok=True)
    with open(os.path.join(fake, "npm.cmd"), "w", newline="\r\n") as f:
        f.write("@echo NPM-CALLED %*\r\n")
    secrets = '[{"name":"STATS_KEY","type":"secret_text"}]' if has_secret else '[{"name":"OTHER","type":"secret_text"}]'
    with open(os.path.join(fake, "npx.cmd"), "w", newline="\r\n") as f:
        f.write("@echo off\r\necho %* | findstr /C:\"secret list\" >nul\r\nif not errorlevel 1 (\r\n  echo " + secrets
                + "\r\n  exit /b 0\r\n)\r\necho REACHED-WRANGLER %*\r\n")
    env["PATH"] = fake + os.pathsep + env.get("PATH", "")
    args = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(folder, "scripts", "deploy_stats.ps1")]
    if dry:
        args.append("-DryRun")
    r = subprocess.run(args, capture_output=True, text=True, env=env, timeout=60)
    return r.returncode, r.stdout + r.stderr


REAL_ID = re.search(r'database_id = "([^"]+)"', toml).group(1)
placeholder = toml.replace(REAL_ID, "TO_FILL")
real_id = toml
rc, out = deploy_run("d1", placeholder, with_env=True)
check(rc != 0 and "TO_FILL" in out and "REACHED-WRANGLER" not in out, "deploy_stats.ps1 refuses a wrangler.toml with database_id TO_FILL")
rc, out = deploy_run("d2", real_id + '\n[vars]\nTEST = "1"\n', with_env=True)
check(rc != 0 and "TEST" in out and "REACHED-WRANGLER" not in out, "deploy_stats.ps1 refuses a wrangler.toml that contains TEST")
rc, out = deploy_run("d3", real_id, with_env=False)
check(rc != 0 and "CLOUDFLARE_API_TOKEN" in out and "REACHED-WRANGLER" not in out, "deploy_stats.ps1 needs the token and account in the environment")
rc, out = deploy_run("d4", real_id, with_env=True)
check(rc == 0 and "REACHED-WRANGLER" in out and "NPM-CALLED ci --ignore-scripts" in out
      and "--no-install wrangler deploy --dry-run" in out,
      f"deploy_stats.ps1 -DryRun runs npm ci --ignore-scripts, then the locked wrangler ({out.strip()[-200:]})")
rc, out = deploy_run("d5", real_id, with_env=True, dry=False, has_secret=False)
check(rc != 0 and "STATS_KEY" in out and "REACHED-WRANGLER" not in out,
      f"deploy_stats.ps1 refuses to deploy when the Worker has no secret STATS_KEY ({out.strip()[-160:]})")
rc, out = deploy_run("d6", real_id, with_env=True, dry=False, has_secret=True)
check(rc == 0 and "REACHED-WRANGLER --no-install wrangler deploy" in out and "NPM-CALLED ci --ignore-scripts" in out,
      f"deploy_stats.ps1 deploys once STATS_KEY is there ({out.strip()[-160:]})")
ps1 = read(DEPLOY_PS1)
check("wrangler@4" not in ps1 and "--yes" not in ps1 and "npm ci --ignore-scripts" in ps1 and "npx --no-install wrangler" in ps1
      and "TWO TOKENS" in ps1 and "STATS_KEY" in ps1, "deploy_stats.ps1: pinned wrangler, no floating version, two-token note")

# ---- 2. the gates of the test hooks (node, fake D1) -----------------------------------------------------------------
GATE_JS = r"""
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import worker from './worker.js';

const KEY = process.env.TEST_STATS_KEY;
function fakeEnv(extra, withKey = true) {
  const log = [];
  const stmt = (sql, args = []) => ({
    bind: (...a) => stmt(sql, a),
    run: async () => { log.push([sql, args]); return { meta: { changes: 1 } }; },
    first: async () => ({ salt: 'ab'.repeat(32), c: 0, has: 0 }),
    all: async () => ({ results: [] }),
    sql, args,
  });
  const DB = {
    prepare: (sql) => stmt(sql),
    batch: async (list) => { for (const s of list) log.push([s.sql, s.args]); return list.map(() => ({ meta: { changes: 1 } })); },
  };
  return { env: { DB, ...(withKey ? { STATS_KEY: KEY } : {}), ...extra }, log };
}
async function run(env, url, init, cf) {
  const req = new Request(url, init);
  Object.defineProperty(req, 'cf', { value: cf });
  const pending = [];
  const ctx = { waitUntil: (p) => pending.push(p), passThroughOnException() {} };
  const res = await worker.fetch(req, env, ctx);
  await Promise.all(pending);
  return res;
}
const H = { 'user-agent': 'Mozilla/5.0 Chrome/120 Safari/537.36', 'cf-connecting-ip': '198.51.100.7' };
const CF = { country: 'EG', city: 'Cairo', region: 'Cairo Governorate', latitude: '30.0444', longitude: '31.2357' };
const DAY = new Date().toISOString().slice(0, 10);
const code = (kind, ip) => crypto.createHmac('sha256', KEY).update(`${DAY}|${kind}|${ip}`).digest('hex').slice(0, 24);
const seenCode = (log, kind) => (log.find(([sql]) => sql.includes('INTO seen(') && sql.includes(`'${kind}'`)) || [, []])[1][1];
const SITE = { method: 'POST', headers: { ...H, origin: 'https://biruni-gis.com', 'sec-fetch-site': 'same-origin' } };

// no TEST: the real Origin is needed, the test headers and the origin override do nothing
{
  const { env, log } = fakeEnv({ TEST_SITE_ORIGIN: 'http://evil.test', TEST_ORIGIN: 'http://evil.test' });
  let res = await run(env, 'https://biruni-gis.com/api/hit', { method: 'POST', headers: { ...H, origin: 'http://evil.test' } }, CF);
  assert.equal(res.status, 204);
  assert.equal(log.length, 0);
  res = await run(env, 'https://biruni-gis.com/api/hit', { method: 'POST',
    headers: { ...H, origin: 'https://biruni-gis.com', 'sec-fetch-site': 'same-origin',
               'x-test-country': 'FR', 'x-test-city': 'Paris', 'x-test-ip': '203.0.113.9' } }, CF);
  assert.equal(res.status, 204);
  const visit = log.find(([sql]) => sql.includes('INTO visits('));
  assert.ok(visit, 'a visit was written');
  assert.deepEqual(visit[1].slice(1), ['EG', 'Cairo Governorate/Cairo']);
  const place = log.find(([sql]) => sql.includes('INTO places('));
  assert.deepEqual(place[1], ['EG', 'Cairo Governorate/Cairo', 30.0, 31.2]);
  assert.equal(JSON.stringify(log).includes('203.0.113.9'), false);
  assert.equal(JSON.stringify(log).includes('198.51.100.7'), false, 'the IP address itself is never written');
  assert.equal(JSON.stringify(log).includes('Mozilla'), false, 'the user agent is never written');
  assert.equal(seenCode(log, 'v'), code('v', '198.51.100.7'), 'the code is the HMAC of day, kind and the real address');
}
// TEST in the environment is not enough: a request for the real host still ignores every hook
{
  const { env, log } = fakeEnv({ TEST: '1', TEST_SITE_ORIGIN: 'http://site.test', TEST_ORIGIN: 'http://evil.test' });
  let res = await run(env, 'https://biruni-gis.com/api/hit', { method: 'POST',
    headers: { ...H, origin: 'http://site.test', 'x-test-country': 'FR', 'x-test-ip': '203.0.113.9' } }, CF);
  assert.equal(res.status, 204);
  assert.equal(log.length, 0, 'the test origin is not accepted on the real host');
  res = await run(env, 'https://biruni-gis.com/api/hit', { ...SITE, headers: { ...SITE.headers,
    'x-test-country': 'FR', 'x-test-city': 'Paris', 'x-test-ip': '203.0.113.9' } }, CF);
  const visit = log.find(([sql]) => sql.includes('INTO visits('));
  assert.deepEqual(visit[1].slice(1), ['EG', 'Cairo Governorate/Cairo'], 'x-test-* headers ignored on the real host');
  assert.equal(seenCode(log, 'v'), code('v', '198.51.100.7'), 'x-test-ip ignored on the real host');
  // the lookalike hosts are not this computer either
  for (const host of ['https://127.0.0.1.evil.example/api/hit', 'https://localhost.evil.example/api/hit']) {
    const r = fakeEnv({ TEST: '1', TEST_SITE_ORIGIN: 'http://site.test' });
    await run(r.env, host, { method: 'POST', headers: { ...H, origin: 'http://site.test' } }, CF);
    assert.equal(r.log.length, 0, host);
  }
}
// with TEST on this computer the hooks work
for (const base of ['http://127.0.0.1:8787', 'http://localhost:8787']) {
  const { env, log } = fakeEnv({ TEST: '1', TEST_SITE_ORIGIN: 'http://site.test' });
  const res = await run(env, `${base}/api/hit`, { method: 'POST',
    headers: { ...H, origin: 'http://site.test', 'x-test-country': 'fr', 'x-test-city': 'Paris', 'x-test-region': 'IDF', 'x-test-ip': '203.0.113.9' } }, CF);
  assert.equal(res.status, 204);
  const visit = log.find(([sql]) => sql.includes('INTO visits('));
  assert.deepEqual(visit[1].slice(1), ['FR', 'IDF/Paris']);
  assert.equal(seenCode(log, 'v'), code('v', '203.0.113.9'));
}
// no cf at all (a request that did not come through Cloudflare): country ZZ, no city
{
  const { env, log } = fakeEnv({});
  await run(env, 'https://biruni-gis.com/api/hit', { method: 'POST',
    headers: { ...H, origin: 'https://biruni-gis.com' } }, undefined);
  const visit = log.find(([sql]) => sql.includes('INTO visits('));
  assert.deepEqual(visit[1].slice(1), ['ZZ', '']);
  assert.equal(log.some(([sql]) => sql.includes('INTO places(')), false);
}
// no STATS_KEY: nothing is counted, nothing fails, nothing is written to the salt table
{
  const { env, log } = fakeEnv({}, false);
  let res = await run(env, 'https://biruni-gis.com/api/hit', SITE, CF);
  assert.equal(res.status, 204);
  res = await run(env, 'https://biruni-gis.com/api/check?v=0.3.15&e=4.2.3&n=d', { headers: H }, CF);
  assert.equal(res.status, 204);
  assert.equal(log.length, 0, JSON.stringify(log));
  const r2 = fakeEnv({ STATS_KEY: '' }, false);
  await run(r2.env, 'https://biruni-gis.com/api/hit', SITE, CF);
  assert.equal(r2.log.length, 0);
}
// the salt table is never read or written (the key is a Worker secret)
{
  const { env, log } = fakeEnv({});
  await run(env, 'https://biruni-gis.com/api/hit', SITE, CF);
  await run(env, 'https://biruni-gis.com/api/check?v=0.3.15&e=4.2.3&n=dm', { headers: H }, CF);
  assert.equal(log.some(([sql]) => /\bsalt\b/i.test(sql)), false);
}
// IPv6: one /64 is one visitor; another /64 is another; IPv4-in-IPv6 is the IPv4 visitor
{
  const codes = [];
  for (const ip of ['2001:db8:aaaa:bbbb::1', '2001:DB8:AAAA:BBBB:ffff:eeee:dddd:cccc', '2001:db8:aaaa:cccc::1', '::ffff:198.51.100.7', '198.51.100.7']) {
    const { env, log } = fakeEnv({ TEST: '1', TEST_SITE_ORIGIN: 'http://site.test' });
    await run(env, 'http://127.0.0.1:1/api/hit', { method: 'POST',
      headers: { ...H, origin: 'http://site.test', 'x-test-ip': ip } }, CF);
    codes.push(seenCode(log, 'v'));
  }
  assert.equal(codes[0], codes[1]);
  assert.notEqual(codes[0], codes[2]);
  assert.equal(codes[3], codes[4]);
  assert.equal(codes[0], code('v', 'v6:2001:0db8:aaaa:bbbb'));
}
// /api/check: GET or POST, 204 no-store always, counted only when the query is valid; kind 'i' code
{
  const { env, log } = fakeEnv({});
  for (const method of ['GET', 'POST']) {
    const res = await run(env, 'https://biruni-gis.com/api/check?v=0.3.15&e=4.2.3&n=dm', { method, headers: { 'user-agent': 'BiruniGIS-update', 'cf-connecting-ip': '198.51.100.7' } }, CF);
    assert.equal(res.status, 204);
    assert.equal(res.headers.get('cache-control'), 'no-store');
  }
  const seen = log.filter(([sql]) => sql.includes('INTO seen('));
  assert.equal(seen.length, 2);
  assert.equal(seen[0][1][1], code('i', '198.51.100.7'));
  const ins = log.filter(([sql]) => sql.includes('INTO installs('));
  assert.equal(ins.length, 4, 'a day row and a month row per check');
  assert.equal(ins[0][1][2], '0.3.15');
  assert.equal(ins[0][1][5], 30, 'the version cap is a parameter of the one statement');
  assert.match(ins[0][0], /^INSERT INTO installs\(day, period, version, engine, country, n\) SELECT .*COUNT\(DISTINCT version\).* WHERE true ON CONFLICT/);
  assert.equal(ins[0][1][1], 'd');
  assert.equal(ins[1][1][1], 'm');
  const bad = fakeEnv({});
  for (const q of ['', '?v=abc&n=d', '?v=0.3.0&n=x', '?v=0.3.0']) {
    const res = await run(bad.env, `https://biruni-gis.com/api/check${q}`, { headers: H }, CF);
    assert.equal(res.status, 204);
  }
  assert.equal(bad.log.length, 0, 'invalid checks count nothing');
  const res = await run(bad.env, 'https://biruni-gis.com/api/check?v=0.3.0&n=d', { method: 'PUT', headers: H }, CF);
  assert.equal(res.status, 405);
  assert.equal(bad.log.length, 0);
}
// the manifest route still counts for old programs (and only a 200 GET with a valid query)
{
  const { env, log } = fakeEnv({});
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response('{"version":"0.3.0"}', { status: 200 });
  try {
    const res = await run(env, 'https://biruni-gis.com/updates/manifest.json?v=0.3.0&e=4.2.3&n=d', { headers: H }, CF);
    assert.equal(res.status, 200);
    assert.equal(log.filter(([sql]) => sql.includes('INTO installs(')).length, 1, 'n=d is one day row');
  } finally {
    globalThis.fetch = realFetch;
  }
}
console.log('GATES_OK');
"""
gate_file = os.path.join(STATS, "_gate_test.mjs")
with open(gate_file, "w", encoding="utf-8", newline="\n") as f:
    f.write(GATE_JS)
try:
    p = subprocess.run([NODE, gate_file], cwd=STATS, capture_output=True, text=True, encoding="utf-8", timeout=60,
                       env=dict(os.environ, TEST_STATS_KEY=STATS_KEY))
finally:
    os.remove(gate_file)
check(p.returncode == 0 and "GATES_OK" in p.stdout,
      f"the test hooks do nothing without TEST; the real Origin and Cloudflare's geography are used ({(p.stderr or p.stdout).strip()[-300:]})")


# ---- 3. wrangler dev --local with a local D1 -----------------------------------------------------------------------
class Origin(BaseHTTPRequestHandler):
    """Stands in for the Pages site: /updates/manifest.json (and nothing else)."""
    state = {"present": True, "body": b'{"format":"biruni-update","version":"0.3.0","files":{}}\n'}
    seen = []

    def log_message(self, *a):
        pass

    def _do(self, head):
        Origin.seen.append((self.command, self.path))
        if self.path.split("?")[0] == "/updates/manifest.json" and Origin.state["present"]:
            body = Origin.state["body"]
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)
        else:
            body = b"not here"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        self._do(False)

    def do_HEAD(self):  # noqa: N802
        self._do(True)


origin_srv = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
threading.Thread(target=origin_srv.serve_forever, daemon=True).start()
ORIGIN_PORT = origin_srv.server_address[1]
SITE_ORIGIN = f"http://127.0.0.1:{ORIGIN_PORT}"


def call(host, port, method, path, headers=None, body=None):
    c = http.client.HTTPConnection(host, port, timeout=30)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


class Dev:
    def __init__(self, name, migrate, key=True):
        self.dir = os.path.join(WORK, name)
        self.port = free_port()
        self.log_path = os.path.join(WORK, name + ".log")
        env = clean_env()
        if migrate:
            subprocess.run([NPX, "--yes", WRANGLER, "d1", "migrations", "apply", "biruni-stats", "--local",
                            "--persist-to", self.dir], cwd=STATS, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=240)
        self.log = open(self.log_path, "w", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen(
            [NPX, "--yes", WRANGLER, "dev", "--local", "--ip", "127.0.0.1", "--port", str(self.port),
             "--inspector-port", str(free_port()), "--persist-to", self.dir, "--test-scheduled",
             # wrangler dev shows the Worker the host of its route (biruni-gis.com); the hooks need 127.0.0.1
             "--local-upstream", f"127.0.0.1:{self.port}",
             "--var", "TEST:1", "--var", f"TEST_ORIGIN:{SITE_ORIGIN}", "--var", f"TEST_SITE_ORIGIN:{SITE_ORIGIN}"]
            + (["--var", f"STATS_KEY:{STATS_KEY}"] if key else []),
            cwd=STATS, env=env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT)
        end = time.time() + 120
        while time.time() < end:
            try:
                if self.get("/api/ping")[0] == 200:
                    return
            except OSError:
                pass
            if self.proc.poll() is not None:
                break
            time.sleep(0.5)
        raise RuntimeError("wrangler dev did not start: " + open(self.log_path, encoding="utf-8", errors="replace").read()[-800:])

    def get(self, path, headers=None, method="GET"):
        return call("127.0.0.1", self.port, method, path, headers)

    def post(self, path, headers=None):
        return call("127.0.0.1", self.port, "POST", path, headers, body=b"")

    def db(self):
        d = os.path.join(self.dir, "v3", "d1", "miniflare-D1DatabaseObject")
        files = [f for f in os.listdir(d) if f.endswith(".sqlite") and f != "metadata.sqlite"]
        con = sqlite3.connect(os.path.join(d, files[0]), timeout=15)
        return con

    def q(self, sql, *args):
        con = self.db()
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def x(self, sql, *args):
        con = self.db()
        try:
            con.execute(sql, args)
            con.commit()
        finally:
            con.close()

    def stop(self):
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True, timeout=30)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.log.close()
        except Exception:  # noqa: BLE001
            pass


def wait_for(fn, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            v = fn()
            if v:
                return v
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.15)
    return False


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def hit(dev, ip, country="EG", city="Cairo", region="Cairo Governorate", lat="30.04", lon="31.24", origin=SITE_ORIGIN,
        ua=UA, method="POST", sec="same-origin", extra=None):
    h = {"User-Agent": ua, "x-test-ip": ip, "x-test-country": country, "x-test-city": city,
         "x-test-region": region, "x-test-lat": lat, "x-test-lon": lon}
    if origin is not None:
        h["Origin"] = origin
    if sec is not None:
        h["Sec-Fetch-Site"] = sec
    h.update(extra or {})
    if method == "POST":
        return dev.post("/api/hit", h)
    return dev.get("/api/hit", h, method=method)


def visits_total(dev):
    return dev.q("select coalesce(sum(n),0) from visits")[0][0]


def check_in(dev, ip, version="0.3.0", e="4.2.3", n="d", country="EG", method="GET", path="/updates/manifest.json", raw_query=None):
    q = raw_query if raw_query is not None else f"?v={version}&e={e}&n={n}"
    return dev.get(path + q, {"x-test-ip": ip, "x-test-country": country, "User-Agent": "BiruniGIS-update"}, method=method)


def installs_total(dev):
    return dev.q("select coalesce(sum(n),0) from installs where period='d'")[0][0]


dev = None
dev_b = None
dev_c = None
dev_n = None
try:
    dev = Dev("a", migrate=True)
    check(dev.get("/api/ping")[0] == 200 and json.loads(dev.get("/api/ping")[2]) == {"ok": True}, "/api/ping answers 200 without the database")
    check(dev.get("/api/nothing")[0] == 404 and dev.get("/api/visitors.json")[0] == 503
          and dev.get("/api/visitors.json")[2] == b"{}",
          "unknown /api paths are 404 and the JSON endpoints are 503 {} until the cron has published")

    # ---- the manifest passes through untouched -------------------------------------------------------------------
    direct = call("127.0.0.1", ORIGIN_PORT, "GET", "/updates/manifest.json")
    plain = dev.get("/updates/manifest.json")
    check(plain[0] == direct[0] == 200 and plain[2] == direct[2] and plain[1]["content-type"] == direct[1]["content-type"],
          "manifest.json without a query is the origin's answer, byte for byte")
    Origin.seen.clear()
    with_q = check_in(dev, "203.0.113.1", n="dm")
    check(with_q[0] == 200 and with_q[2] == direct[2] and with_q[1]["content-type"] == direct[1]["content-type"],
          "manifest.json with the counting query is the same bytes and status")
    check(Origin.seen and Origin.seen[-1] == ("GET", "/updates/manifest.json?v=0.3.0&e=4.2.3&n=dm"),
          f"the origin gets the request as it came, query included ({Origin.seen[-1:]})")
    ok = wait_for(lambda: dev.q("select coalesce(sum(n),0) from installs")[0][0] == 2)
    rows = dev.q("select day, period, version, engine, country, n from installs order by period")
    check(ok and rows == [(TODAY, "d", "0.3.0", "4.2", "EG", 1), (TODAY[:7], "m", "0.3.0", "4.2", "EG", 1)],
          f"n=dm counts one day row and one month row, engine reduced to major.minor ({rows})")
    check(visits_total(dev) == 0, "a counted check writes nothing to the website visits")

    Origin.state["present"] = False
    miss = check_in(dev, "203.0.113.2")
    direct404 = call("127.0.0.1", ORIGIN_PORT, "GET", "/updates/manifest.json")
    check(miss[0] == direct404[0] == 404 and miss[2] == direct404[2], "a 404 from the origin stays a 404 with the origin's body")
    Origin.state["present"] = True

    before = installs_total(dev)
    for label, kw in (
        ("no query", dict(raw_query="")),
        ("bad version text", dict(raw_query="?v=abc&n=d")),
        ("version with two numbers", dict(raw_query="?v=1.2&n=d")),
        ("version too long", dict(raw_query="?v=123.1.1&n=d")),
        ("version with a tail", dict(raw_query="?v=0.3.0-evil&n=d")),
        ("n missing", dict(raw_query="?v=0.3.0")),
        ("n unknown", dict(raw_query="?v=0.3.0&n=x")),
        ("n=m alone", dict(raw_query="?v=0.3.0&n=m")),
        ("version injection", dict(raw_query="?v=0.3.0%27%3Bdrop&n=d")),
    ):
        r = check_in(dev, "203.0.113.3", **kw)
        check(r[0] == 200 and r[2] == direct[2], f"rejected query still gets the manifest: {label}")
    head = check_in(dev, "203.0.113.4", method="HEAD")
    r404sig = check_in(dev, "203.0.113.5", path="/updates/manifest.sig")
    check(head[0] == 200, "HEAD with a valid query is answered")
    time.sleep(1.2)
    check(installs_total(dev) == before, "invalid queries, HEAD, and other paths count nothing")

    # barrier then: engine variants and countries
    check_in(dev, "203.0.113.10", version="0.3.1", e="4.21.3-x", country="eg")
    r_t1 = check_in(dev, "203.0.113.11", version="0.3.1", country="T1", raw_query="?v=0.3.1&e=%3Cscript%3E&n=d")
    check(r_t1[0] == 200, "a malformed engine value in the query still gets the manifest")
    check_in(dev, "203.0.113.12", version="0.3.1", e="4.2", country="XX")
    check_in(dev, "203.0.113.13", version="0.3.1", e="4.2", country="qq1")
    wait_for(lambda: dev.q("select coalesce(sum(n),0) from installs where version='0.3.1' and period='d'")[0][0] >= 4)
    time.sleep(0.5)
    got = dev.q("select engine, country, n from installs where version='0.3.1' order by engine, country")
    check(sorted(got) == sorted([("4.21", "EG", 1), ("", "ZZ", 1), ("4.2", "ZZ", 2)]),
          f"engine reduced to digits.digits or '', country EG/ZZ (XX, T1 and junk become ZZ) ({got})")
    # NAT cap: 25 checks from one address count 20
    for i in range(25):
        check_in(dev, "203.0.113.50", version="0.3.9", n="d", country="NZ")
    wait_for(lambda: dev.q("select coalesce(sum(n),0) from installs where version='0.3.9'")[0][0] >= 20)
    time.sleep(1.0)
    cap = dev.q("select coalesce(sum(n),0) from installs where version='0.3.9'")[0][0]
    check(cap == 20, f"one address counts at most 20 update checks a day ({cap})")
    seen_i = dev.q("select n from seen where kind='i' and n >= 20")
    check(seen_i == [(20,)], f"the scrambled code of that address stops at 20 ({seen_i})")

    # ---- website hits ---------------------------------------------------------------------------------------------
    r = hit(dev, "198.51.100.1")
    check(r[0] == 204 and r[2] == b"" and "access-control-allow-origin" not in r[1], "a hit answers 204 with no CORS headers")
    check(wait_for(lambda: visits_total(dev) == 1), "the first hit of an address is counted")
    hit(dev, "198.51.100.1", country="EG")
    hit(dev, "198.51.100.1", city="Elsewhere")
    time.sleep(1.0)
    check(visits_total(dev) == 1, "the same address again the same day is not counted again")
    hit(dev, "198.51.100.2")
    check(wait_for(lambda: visits_total(dev) == 2), "another address is counted")
    n_seen = dev.q("select count(*) from seen where kind='v'")[0][0]
    check(n_seen == 2, f"seen holds one scrambled code per address ({n_seen})")

    negatives = [
        ("GET", dict(method="GET")),
        ("PUT", dict(method="PUT")),
        ("cross-origin", dict(origin="https://evil.example")),
        ("no Origin", dict(origin=None)),
        ("the real site origin while testing", dict(origin="https://biruni-gis.com")),
        ("Sec-Fetch-Site cross-site", dict(sec="cross-site")),
        ("Sec-Fetch-Site same-site", dict(sec="same-site")),
        ("bot user agent", dict(ua="Googlebot/2.1 (+http://www.google.com/bot.html)")),
        ("headless user agent", dict(ua="Mozilla/5.0 HeadlessChrome/120.0 Safari/537.36")),
        ("curl", dict(ua="curl/8.4.0")),
    ]
    for label, kw in negatives:
        ip = "198.51.100." + str(100 + negatives.index((label, kw)))
        r = hit(dev, ip, **kw)
        check(r[0] in (204, 405), f"{label}: answered {r[0]}")
    hit(dev, "198.51.100.3")      # the barrier
    check(wait_for(lambda: visits_total(dev) == 3), "a normal hit after the refused ones is counted")
    time.sleep(0.8)
    check(visits_total(dev) == 3, "non-POST, cross-origin, wrong Sec-Fetch-Site and bot hits are not counted")
    check(hit(dev, "198.51.100.4", sec=None)[0] == 204 and wait_for(lambda: visits_total(dev) == 4),
          "a browser that sends no Sec-Fetch-Site is still counted")

    # k-anonymity: a city of 4 stays hidden, a city of 5 shows; countries always
    for i in range(4):
        hit(dev, f"198.51.100.{20 + i}", city="Giza", region="Giza Governorate", lat="30.0", lon="31.2")
    for i in range(5):
        hit(dev, f"198.51.100.{30 + i}", city="Alexandria", region="Alexandria Governorate", lat="31.2", lon="29.9")
    long_name = "L" * 90
    for i in range(5):
        hit(dev, f"198.51.100.{40 + i}", country="FR", city=long_name, region="R", lat="48.86", lon="2.35")
    for i in range(2):
        hit(dev, f"198.51.100.{60 + i}", country="XX", city="", region="", lat="", lon="")
    hit(dev, "198.51.100.70", country="DE", city="Berlin\x7f", region="Berlin", lat="52.52", lon="13.40")
    expect = 4 + 4 + 5 + 5 + 2 + 1
    ok = wait_for(lambda: visits_total(dev) == expect, 25)
    check(ok, f"all distinct addresses were counted ({visits_total(dev)} of {expect})")
    cities = dict(((c, ci), n) for c, ci, n in dev.q("select country, city, sum(n) from visits group by country, city"))
    check(("FR", "R/" + "L" * 64) in cities, "a city name is cut at 64 characters")
    check(dev.q("select count(*) from places where country='XX'")[0][0] == 0
          and dev.q("select count(*) from visits where country='ZZ' and city=''")[0][0] == 1, "XX counts as ZZ with no city and no coordinates")
    pl = dev.q("select lat, lon from places where city='Giza Governorate/Giza'")
    check(pl == [(30.0, 31.2)], f"a city's coordinates are kept once, one decimal ({pl})")

    # ---- the cron ----------------------------------------------------------------------------------------------------
    yday, old400, old500 = day_offset(-1), day_offset(-401), day_offset(-500)
    dev.x("insert into salt(day, salt) values('2020-01-01', 'old')")
    dev.x("insert into salt(day, salt) values(?, 'yesterday')", yday)
    dev.x("insert into salt(day, salt) values(?, 'left by an older version')", TODAY)
    dev.x("insert into seen(day, kind, h, n) values('2020-01-01', 'v', 'aaaa', 1)")
    dev.x("insert into seen(day, kind, h, n) values(?, 'i', 'bbbb', 3)", yday)
    dev.x("insert into visits(day, country, city, n) values(?, 'EG', 'Cairo Governorate/Cairo', 7)", yday)
    dev.x("insert into visits(day, country, city, n) values(?, 'EG', 'Cairo Governorate/Cairo', 3)", old500)
    dev.x("insert into visits(day, country, city, n) values(?, 'EG', 'Cairo Governorate/Cairo', 2)", old400)
    dev.x("insert into installs(day, period, version, engine, country, n) values(?, 'd', '0.3.0', '4.2', 'EG', 1)", day_offset(-900))
    dev.x("insert into installs(day, period, version, engine, country, n) values(?, 'd', '0.3.0', '4.2', 'EG', 4)", day_offset(-2))
    today_seen = dev.q("select count(*) from seen where day=?", TODAY)[0][0]
    check(today_seen > 0, "today's codes exist before the cron")

    r = dev.get("/cdn-cgi/handler/scheduled")
    check(r[0] == 200, f"the scheduled handler ran ({r[0]})")
    check(wait_for(lambda: dev.q("select count(*) from published")[0][0] == 2, 20), "the cron published both documents")
    check(dev.q("select count(*) from seen where day < ?", TODAY)[0][0] == 0, "the cron empties seen of every earlier day")
    check(dev.q("select count(*) from seen where day=?", TODAY)[0][0] == today_seen, "... and keeps today's codes")
    check(dev.q("select count(*) from salt")[0][0] == 0, "the cron deletes every row the salt table still holds (nothing writes it any more)")
    vt = dev.q("select n from visits_total where country='EG' and city='Cairo Governorate/Cairo'")
    check(vt == [(7 + 3 + 2,)], f"finished days are rolled into visits_total ({vt})")
    check(dev.q("select count(*) from visits where day < ?", day_offset(-399))[0][0] == 0, "daily rows older than 400 days are deleted")
    check(dev.q("select count(*) from visits where day=?", yday)[0][0] == 1, "yesterday's row is still there")
    check(dev.q("select v from meta where k='rolled'") == [(yday,)], "the rolled marker is yesterday")
    check(dev.q("select count(*) from installs where day=?", day_offset(-900))[0][0] == 0
          and dev.q("select count(*) from installs where day=?", day_offset(-2))[0][0] == 1, "install rows older than 800 days are deleted")
    dev.get("/cdn-cgi/handler/scheduled")
    time.sleep(1.5)
    vt2 = dev.q("select n from visits_total where country='EG' and city='Cairo Governorate/Cairo'")
    check(vt2 == vt, f"a second cron run does not roll the same days twice ({vt2})")

    st, hd, body = dev.get("/api/visitors.json")
    check(st == 200 and hd.get("cache-control") == "public, max-age=900" and hd.get("content-type", "").startswith("application/json")
          and hd.get("x-content-type-options") == "nosniff", f"visitors.json headers {st} {hd.get('cache-control')}")
    vj = json.loads(body)
    d30, allp = vj["periods"]["d30"], vj["periods"]["all"]
    names30 = [c[0] for c in d30["cities"]]
    check(vj["k"] == 5 and "Alexandria" in names30 and "Giza" not in names30 and "Berlin" not in names30,
          f"a city of 5 is published, a city of 4 and a city of 1 are not ({names30})")
    eg30 = dict(d30["countries"]).get("EG")
    check(eg30 is not None and eg30 >= 4 + 5 + 7, f"the hidden cities stay in the country total (EG {eg30})")
    c30 = dict(d30["countries"])
    check(c30.get("ZZ") == 2 + 1 and "DE" not in c30 and c30.get("FR") == 5,
          f"a country with fewer than 5 visits is folded into ZZ together with the unknown ones; 5 stay ({c30})")
    check(all(n >= 5 for k, n in d30["countries"] if k != "ZZ"), "every published country has at least 5")
    check(d30["total"] == sum(n for _, n in d30["countries"]), "the total is the sum of the countries")
    check(dict(allp["countries"]).get("EG") == eg30 + 3 + 2 and allp["total"] == d30["total"] + 5,
          f"all time adds the deleted old days (EG {dict(allp['countries']).get('EG')} vs {eg30})")
    check(all(len(c) == 5 and isinstance(c[2], (int, float)) and isinstance(c[3], (int, float)) for c in d30["cities"]), "cities are [name, country, lat, lon, n]")
    check("Cairo" in [c[0] for c in d30["cities"]] and any(c[0] == "L" * 64 for c in d30["cities"]), "cities show the name without the region; long names are cut")
    st, hd, body = dev.get("/api/installs.json")
    ij = json.loads(body)
    last = ij["daily"][-1]
    check(st == 200 and last["day"] == TODAY and last["total"] == sum(last["versions"].values()) == sum(last["countries"].values()),
          "installs.json: a day's total equals its versions and its countries")
    check(set(last) == {"day", "total", "versions", "countries"} and all(isinstance(v, int) for v in last["versions"].values()),
          "installs.json has no country-by-version cells")
    check(ij["monthly"] and ij["monthly"][-1]["month"] == TODAY[:7] and ij["monthly"][-1]["total"] == 1, f"installs.json monthly {ij['monthly']}")
    check(any(d["day"] == day_offset(-2) and d["total"] == 4 for d in ij["daily"]), "an older day is listed with its count")

    # ---- the version cap and what is stored ------------------------------------------------------------------------
    for i in range(33):
        check_in(dev, f"203.0.114.{i}", version=f"0.4.{i}", n="d", country="DK")
    wait_for(lambda: dev.q("select count(*) from installs where country='DK'")[0][0] >= 20, 30)
    time.sleep(2.0)
    vers = [v for (v,) in dev.q("select distinct version from installs where period='d' and day=?", TODAY)]
    check(len(vers) <= 31 and "other" in vers, f"at most 30 versions a day, the rest are 'other' ({len(vers)} kept)")

    dump = ""
    con = dev.db()
    try:
        for (t,) in con.execute("select name from sqlite_master where type='table'").fetchall():
            for row in con.execute(f'select * from "{t}"').fetchall():
                dump += "|".join(str(x) for x in row) + "\n"
    finally:
        con.close()
    check(not re.search(r"\b(198\.51\.100|203\.0\.11[34])\.", dump) and "Mozilla" not in dump and "BiruniGIS" not in dump
          and "127.0.0.1" not in dump, "no IP address, user agent or referrer is in any table")
    hashes = [h for (h,) in dev.q("select h from seen")]
    check(hashes and all(re.fullmatch(r"[0-9a-f]{24}", h) or h in ("aaaa", "bbbb") for h in hashes), "the scrambled codes are 24 hex characters")

    # ---- the keyed code, one /64, /api/check -----------------------------------------------------------------------
    def mac(kind, ip, day=TODAY):
        return hmac.new(STATS_KEY.encode(), f"{day}|{kind}|{ip}".encode(), hashlib.sha256).hexdigest()[:24]

    codes_v = {h for (h,) in dev.q("select h from seen where kind='v'")}
    codes_i = {h for (h,) in dev.q("select h from seen where kind='i'")}
    check(mac("v", "198.51.100.1") in codes_v and mac("i", "203.0.113.50") in codes_i and mac("v", "203.0.113.50") not in codes_v,
          "the stored codes are HMAC-SHA-256(STATS_KEY, day|kind|address), recomputed here")
    base = visits_total(dev)
    hit(dev, "2001:db8:aaaa:bbbb::1")
    check(wait_for(lambda: visits_total(dev) == base + 1), "an IPv6 visitor is counted")
    hit(dev, "2001:DB8:AAAA:BBBB:1:2:3:4")
    hit(dev, "2001:db8:aaaa:bbbb:ffff:ffff:ffff:ffff")
    time.sleep(1.0)
    check(visits_total(dev) == base + 1, "other addresses of the same /64 are the same visitor")
    hit(dev, "2001:db8:aaaa:cccc::1")
    check(wait_for(lambda: visits_total(dev) == base + 2), "another /64 is another visitor")
    hit(dev, "::ffff:198.51.100.1")
    time.sleep(1.0)
    check(visits_total(dev) == base + 2, "an IPv4 address inside IPv6 is the IPv4 visitor (counted before today)")
    check(mac("v", "v6:2001:0db8:aaaa:bbbb") in {h for (h,) in dev.q("select h from seen where kind='v'")},
          "an IPv6 visitor's code is made from its /64, never from the full address")

    before = installs_total(dev)
    chk_h = {"x-test-ip": "203.0.113.150", "x-test-country": "EG", "User-Agent": "BiruniGIS-update"}
    r = dev.get("/api/check?v=0.3.5&e=4.2.3&n=d", chk_h)
    check(r[0] == 204 and r[2] == b"" and r[1].get("cache-control") == "no-store" and "access-control-allow-origin" not in r[1],
          f"/api/check answers 204 no-store ({r[0]})")
    check(wait_for(lambda: installs_total(dev) == before + 1), "a GET /api/check counts one update check")
    r = dev.post("/api/check?v=0.3.5&e=4.2.3&n=d", dict(chk_h, **{"x-test-ip": "203.0.113.151"}))
    check(r[0] == 204 and wait_for(lambda: installs_total(dev) == before + 2), "a POST /api/check counts too")
    for q in ("", "?v=abc&n=d", "?v=0.3.5&n=x", "?v=0.3.5&n=m", "?v=0.3.5%27;drop&n=d"):
        r = dev.get("/api/check" + q, dict(chk_h, **{"x-test-ip": "203.0.113.152"}))
        check(r[0] == 204, f"/api/check{q!r} answers 204")
    time.sleep(1.0)
    check(installs_total(dev) == before + 2, "invalid /api/check queries count nothing")
    check(dev.get("/api/check", method="PUT")[0] == 405, "/api/check refuses other methods")
    check(dev.q("select count(*) from salt")[0][0] == 0, "no row was ever written to the salt table")

    # ---- fails open: the database throws -------------------------------------------------------------------------
    dev_b = Dev("b", migrate=False)
    Origin.seen.clear()
    r = check_in(dev_b, "203.0.113.200", n="dm")
    check(r[0] == 200 and r[2] == direct[2], "the origin still answers with its manifest when D1 throws")
    r = hit(dev_b, "198.51.100.200")
    check(r[0] == 204, "a hit still answers 204 when D1 throws")
    check(dev_b.get("/api/visitors.json")[0] == 503 and dev_b.get("/api/installs.json")[2] == b"{}",
          "the JSON endpoints answer 503 {} when D1 throws")
    r = dev_b.get("/cdn-cgi/handler/scheduled")
    check(dev_b.get("/api/ping")[0] == 200, "the Worker keeps running after a failed cron")

    # ---- many different versions at the same moment: the cap holds ------------------------------------------------
    dev_c = Dev("c", migrate=True)
    from concurrent.futures import ThreadPoolExecutor

    def fire(i):
        return dev_c.get(f"/api/check?v=0.7.{i}&e=4.2.3&n=d", {"x-test-ip": f"192.0.2.{i + 1}", "x-test-country": "NO"})[0]

    with ThreadPoolExecutor(16) as ex:
        codes = list(ex.map(fire, range(60)))
    check(set(codes) == {204}, "60 simultaneous checks all answer 204")
    wait_for(lambda: dev_c.q("select coalesce(sum(n),0) from installs where period='d'")[0][0] >= 60, 40)
    time.sleep(1.0)
    per = dev_c.q("select version, sum(n) from installs where period='d' and day=? group by version", TODAY)
    check(len(per) <= 31 and "other" in {v for v, _ in per} and sum(n for _, n in per) == 60,
          f"60 distinct versions at once: at most 30 plus 'other', and every check counted once ({len(per)} labels)")

    # ---- no STATS_KEY: nothing is counted and nothing fails -------------------------------------------------------
    dev_n = Dev("n", migrate=True, key=False)
    r = hit(dev_n, "198.51.100.1")
    check(r[0] == 204, "a hit answers 204 without STATS_KEY")
    r = dev_n.get("/api/check?v=0.3.5&e=4.2.3&n=dm", {"x-test-ip": "203.0.113.1"})
    check(r[0] == 204, "/api/check answers 204 without STATS_KEY")
    r = check_in(dev_n, "203.0.113.2", n="dm")
    check(r[0] == 200 and r[2] == direct[2], "the manifest is still the origin's answer without STATS_KEY")
    time.sleep(1.5)
    counted = sum(dev_n.q(f"select count(*) from {t}")[0][0] for t in ("seen", "visits", "installs", "places", "salt"))
    check(counted == 0, f"without STATS_KEY no row is written anywhere ({counted})")
    dev_n.get("/cdn-cgi/handler/scheduled")
    check(wait_for(lambda: dev_n.q("select count(*) from published")[0][0] == 2, 20), "the cron still publishes without STATS_KEY")
finally:
    for d in (dev, dev_b, dev_c, dev_n):
        if d:
            d.stop()
    origin_srv.shutdown()

# ---- 4. the map: files and projection -------------------------------------------------------------------------------
svg_path = os.path.join(SITE, "assets", "world.svg")
svg = read(svg_path)
check(os.path.getsize(svg_path) < 150 * 1024, f"world.svg is {os.path.getsize(svg_path) / 1024:.0f} KB (under 150 KB)")
check(svg.startswith("<svg ") and "<script" not in svg and " style=" not in svg and "<image" not in svg and "onload" not in svg.lower()
      and "#E9EEEC" in svg and svg.count("<path") > 150, "world.svg is plain shapes in the light land colour")
cj = json.load(open(os.path.join(SITE, "assets", "countries.json"), encoding="utf-8"))
check(all(re.fullmatch(r"[A-Z]{2}", k) for k in cj) and "-99" not in cj and len(cj) >= 240, f"countries.json has {len(cj)} ISO-2 keys and no -99")
check(all(k in cj for k in ("FR", "NO", "XK", "TW", "EG", "SA", "US", "SG", "CY", "SO")), "the -99 fix-ups are in: France, Norway, Kosovo, Taiwan and the rest")
check(cj["FR"][2] == "France" and cj["NO"][3] == "النرويج" and cj["XK"][3] == "كوسوفو" and cj["TW"][3] == "تايوان" and cj["EG"][3] == "مصر",
      "English and Arabic names are in countries.json")
check(all(0 <= v[0] <= 1000 and 0 <= v[1] <= 440 for v in cj.values()), "every label point is inside the map frame")

from make_site_map import HEIGHT, project  # noqa: E402

PARITY_JS = r"""
const api = require(process.argv[2]);
const pts = JSON.parse(process.argv[3]);
console.log(JSON.stringify({ proj: pts.map(([lon, lat]) => api.project(lon, lat)), W: api.WIDTH, H: api.HEIGHT }));
"""
pts = [[0, 0], [31.2, 30.0], [-180, 0], [180, 0], [-122.4, 37.8], [151.2, -33.9], [0, 84], [0, -58], [-70, -55], [105, 70], [2.35, 48.86], [-0.0001, 0.0001]]
pj = os.path.join(WORK, "parity.cjs")
with open(pj, "w", encoding="utf-8", newline="\n") as f:
    f.write(PARITY_JS)
p = subprocess.run([NODE, pj, os.path.join(SITE, "assets", "visitors-map.js"), json.dumps(pts)], capture_output=True, text=True, timeout=30)
js = json.loads(p.stdout) if p.returncode == 0 else {}
worst = max((abs(a - b) for (lon, lat), (jx, jy) in zip(pts, js.get("proj", [])) for a, b in zip(project(lon, lat), (jx, jy))), default=9)
check(p.returncode == 0 and worst < 1e-9 and abs(js["H"] - HEIGHT) < 1e-9 and js["W"] == 1000,
      f"the JavaScript Equal Earth projection agrees with the Python one (largest difference {worst:.2e}) {p.stderr.strip()[-200:]}")
check(abs(project(0, 0)[0] - 500) < 1e-6 and abs(project(-180, 0)[0]) < 1e-6 and abs(project(180, 0)[0] - 1000) < 1e-6,
      "the projection spans 0 to 1000 across the equator")

LAYOUT_JS = r"""
const api = require(process.argv[2]);
const period = { total: 40, countries: [['EG', 30], ['FR', 8], ['ZZ', 2]],
  cities: [['Cairo', 'EG', 30.0, 31.2, 20], ['Paris', 'FR', 48.9, 2.4, 5]] };
const names = { EG: [577, 143, 'Egypt', 'x'], FR: [505, 77, 'France', 'y'], ZZ: undefined };
const lay = api.layout(period, names);
console.log(JSON.stringify({ lay, bad: api.layout({ countries: 1 }, names), empty: api.layout({ total: 0, countries: [], cities: [] }, names),
  r1: api.radius(1, 100), r100: api.radius(100, 100), en: api.TXT.en.sum(1, 1, false), ar: api.TXT.ar.sum(2, 2, true) }));
"""
lj = os.path.join(WORK, "layout.cjs")
with open(lj, "w", encoding="utf-8", newline="\n") as f:
    f.write(LAYOUT_JS)
p = subprocess.run([NODE, lj, os.path.join(SITE, "assets", "visitors-map.js")], capture_output=True, text=True, encoding="utf-8", timeout=30)
lo = json.loads(p.stdout) if p.returncode == 0 else {}
lay = lo.get("lay") or {}
kinds = [(d["kind"], d["country"], d["n"]) for d in lay.get("dots", [])]
check(lay.get("total") == 40 and lay.get("countries") == 2 and ("city", "EG", 20) in kinds and ("city", "FR", 5) in kinds
      and ("country", "EG", 10) in kinds and ("country", "FR", 3) in kinds and len(kinds) == 4 and kinds[0] == ("city", "EG", 20),
      f"dots: cities plus the part of each country that no published city explains, biggest first ({kinds})")
check(lo.get("bad") is None and lo.get("empty", {}).get("total") == 0 and lo.get("r100", 0) > lo.get("r1", 99) > 0, "a bad or empty answer gives no dots; the radius grows with the count")
check(lo.get("en") == "1 visit from 1 country in the last 30 days" and "2 دولة" in lo.get("ar", ""), f"summary text in both languages ({lo.get('en')})")

# ---- 5. the page files are CSP-safe ---------------------------------------------------------------------------------
FORBIDDEN = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", ".style.", "style.cssText",
             'setAttribute("style"', "setAttribute('style'")
for rel in ("assets/visitors-map.js", "stats/index.html"):
    text = read(os.path.join(SITE, rel))
    bad = [t for t in FORBIDDEN if t in text]
    check(not bad, f"{rel}: no innerHTML, style writes, eval or document.write ({bad})")
check(" style=" not in read(os.path.join(SITE, "stats", "index.html")) and " style=" not in read(os.path.join(SITE, "assets", "visitors-map.css")),
      "no style= attribute in the stats page or the map css")
home = read(os.path.join(SITE, "index.html"))
# robust to a redesigned page: the drop-in block, its files and the beacon, not their exact place
check(re.search(r'<section[^>]*\bid="visitors"[^>]*\bhidden', home) is not None and 'src="assets/world.svg"' in home
      and 'class="vm-dots"' in home and 'class="vm-sum"' in home
      and 'href="assets/visitors-map.css"' in home and re.search(r'<script src="assets/visitors-map.js"[^>]*defer', home) is not None
      and 'fetch("/api/hit"' in home, "the home page has the map block, its files and the beacon")
check(all(t in home for t in ("navigator.webdriver", "document.prerendering", "navigator.globalPrivacyControl", 'doNotTrack === "1"')),
      "the beacon is skipped for automation, prerendering, Global Privacy Control and Do Not Track")
vis = re.search(r'<section[^>]*id="visitors".*?</section>', home, re.S)
check(vis is not None and "البيروني" not in vis.group(0), "the map block says «بيروني», not «البيروني»")
priv = read(os.path.join(SITE, "privacy.html"))
check('id="counting"' in priv and "Counting without tracking" in priv and "العدّ دون تتبّع" in priv,
      "privacy.html has the counting section in both languages")
counting = re.findall(r'id="counting[^"]*".*?(?=<h2|</section>|$)', priv, re.S)
check(len(counting) == 2 and all("البيروني" not in c for c in counting), "the counting sections say «بيروني», not «البيروني»")
check(read(os.path.join(SITE, "stats", "index.html")).count('name="robots" content="noindex"') == 1, "the stats page is noindex")

stats_page = read(os.path.join(SITE, "stats", "index.html"))
check("api.github.com" not in stats_page and "github.com/repos" not in stats_page,
      "the stats page does not call GitHub: a visitor's address goes to us only")
check("downloads" in stats_page and "releases" in stats_page and stats_page.count("getJson(") == 4,
      "the download table is read from installs.json (downloads.releases): three files are fetched, all ours")
check("approximate" in stats_page and "تقريبية" in stats_page, "the numbers are called approximate in both languages")
script = re.search(r"<script>(.*?)</script>", stats_page, re.S).group(1)
chk_js = os.path.join(WORK, "stats_page.js")
with open(chk_js, "w", encoding="utf-8", newline="\n") as f:
    f.write(script)
p = subprocess.run([NODE, "--check", chk_js], capture_output=True, text=True, timeout=30)
check(p.returncode == 0, f"the script of the stats page is valid JavaScript ({p.stderr.strip()[-200:]})")
priv_text = re.sub(r"\s+", " ", priv)
check("keyed hash (HMAC-SHA-256)" in priv_text and "separate request" in priv_text and "backups that Cloudflare keeps" in priv_text
      and "relay.biruni-gis.com" in priv_text and "approximate" in priv_text and "asks GitHub" not in priv_text and "Google Fonts" not in priv_text,
      "privacy.html (English): keyed hash, the separate check request, backups, the relay's counters, approximate numbers; no GitHub or Google Fonts claim")
check("HMAC-SHA-256" in priv_text and "طلبًا صغيرًا منفصلًا" in priv_text and "نسخ احتياطية للقاعدة" in priv_text
      and "relay.biruni-gis.com" in priv_text and "تقريبية" in priv_text and "من GitHub" not in priv_text and "Google Fonts" not in priv_text,
      "privacy.html (Arabic): the same points, and no GitHub or Google Fonts claim")

shutil.rmtree(WORK, ignore_errors=True)
print(f"\n{'FAILED ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
sys.exit(1 if failures else 0)
