/* Visitors map for biruni-gis.com: dots over assets/world.svg from /api/visitors.json.
 *
 * Drop-in block (any page, any design): <section id="visitors" hidden> with an <img src="assets/world.svg">,
 * <svg class="vm-dots" viewBox="0 0 1000 437.4">, <p class="vm-sum">, optional <ol class="vm-top"> and two
 * <button class="vm-tab" data-p="d30|all">. The section stays hidden on any error.
 * CSP-safe: no HTML strings, no style attributes; elements come from createElementNS / createElement + textContent.
 * The projection is the same function as scripts/make_site_map.py (tests/test_stats_worker.py checks both).
 */
(function () {
  "use strict";

  // ---- Equal Earth projection (keep in step with scripts/make_site_map.py) ----------------------------------------
  var A1 = 1.340264, A2 = -0.081106, A3 = 0.000893, A4 = 0.003796;
  var WIDTH = 1000, LAT_TOP = 84, LAT_BOTTOM = -58;

  function equalEarth(lon, lat) {
    var lam = lon * Math.PI / 180;
    var th = Math.asin(Math.sqrt(3) / 2 * Math.sin(lat * Math.PI / 180));
    var t2 = th * th, t6 = t2 * t2 * t2;
    return [
      2 * Math.sqrt(3) * lam * Math.cos(th) / (3 * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2))),
      th * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))
    ];
  }
  var X0 = equalEarth(-180, 0)[0], X1 = equalEarth(180, 0)[0];
  var YT = equalEarth(0, LAT_TOP)[1], YB = equalEarth(0, LAT_BOTTOM)[1];
  var SCALE = WIDTH / (X1 - X0);
  var HEIGHT = (YT - YB) * SCALE;

  function project(lon, lat) {
    var p = equalEarth(lon, lat);
    return [(p[0] - X0) * SCALE, (YT - p[1]) * SCALE];
  }

  // ---- texts -------------------------------------------------------------------------------------------------------
  var TXT = {
    en: {
      sum: function (n, m, all) {
        return fmtNum(n) + (n === 1 ? " visit" : " visits") + " from " + fmtNum(m) + (m === 1 ? " country" : " countries") +
          (all ? " in total" : " in the last 30 days");
      },
      unknown: "Unknown", visits: "visits"
    },
    ar: {
      sum: function (n, m, all) {
        return fmtNum(n) + " زيارة من " + fmtNum(m) + " دولة" + (all ? " في المجموع" : " خلال آخر 30 يومًا");
      },
      unknown: "غير معروف", visits: "زيارة"
    }
  };

  function fmtNum(n) {
    try { return n.toLocaleString("en"); } catch (e) { return String(n); }
  }

  function radius(n, max) {
    return Math.round((3 + 11 * Math.sqrt(n / max)) * 10) / 10;
  }

  // ---- data -> dots ------------------------------------------------------------------------------------------------
  // Returns {total, countries, dots:[{kind, x, y, r, n, name, country}], top:[[iso, n]]} for one period.
  function layout(period, names) {
    var out = { total: 0, countries: 0, dots: [], top: [] };
    if (!period || !Array.isArray(period.countries) || !Array.isArray(period.cities)) return null;
    var shown = {};
    var max = 1, i, r;
    for (i = 0; i < period.cities.length; i++) max = Math.max(max, period.cities[i][4] | 0);
    for (i = 0; i < period.countries.length; i++) max = Math.max(max, period.countries[i][1] | 0);
    out.total = period.total | 0;
    out.countries = period.countries.filter(function (c) { return c[0] !== "ZZ"; }).length;
    out.top = period.countries.slice(0, 6);
    for (i = 0; i < period.cities.length; i++) {
      r = period.cities[i];
      var lon = Number(r[3]), lat = Number(r[2]), n = r[4] | 0;
      shown[r[1]] = (shown[r[1]] || 0) + n;
      if (!isFinite(lon) || !isFinite(lat) || lat > LAT_TOP || lat < LAT_BOTTOM || n < 1) continue;
      var p = project(lon, lat);
      out.dots.push({ kind: "city", x: p[0], y: p[1], r: radius(n, max), n: n, name: String(r[0]), country: String(r[1]) });
    }
    for (i = 0; i < period.countries.length; i++) {
      var iso = period.countries[i][0], total = period.countries[i][1] | 0;
      var rest = total - (shown[iso] || 0);
      var c = names && names[iso];
      if (rest < 1 || !c) continue;
      out.dots.push({ kind: "country", x: Number(c[0]), y: Number(c[1]), r: radius(rest, max), n: rest, name: "", country: iso });
    }
    out.dots.sort(function (a, b) { return b.n - a.n; });
    return out;
  }

  var api = { project: project, equalEarth: equalEarth, layout: layout, radius: radius, WIDTH: WIDTH, HEIGHT: HEIGHT, TXT: TXT };
  if (typeof module === "object" && module.exports) { module.exports = api; return; }
  if (typeof document === "undefined") return;

  // ---- page --------------------------------------------------------------------------------------------------------
  var SVGNS = "http://www.w3.org/2000/svg";

  function init() {
    var root = document.getElementById("visitors");
    if (!root || typeof fetch !== "function") return;
    var svg = root.querySelector(".vm-dots");
    var sum = root.querySelector(".vm-sum");
    var topList = root.querySelector(".vm-top");
    var tabs = root.querySelectorAll(".vm-tab");
    if (!svg || !sum) return;

    var data = null, names = {}, period = "d30";

    function lang() { return document.documentElement.lang === "ar" ? "ar" : "en"; }
    function countryName(iso) {
      var t = TXT[lang()];
      if (iso === "ZZ") return t.unknown;
      var c = names[iso];
      return c ? (lang() === "ar" && c[3] ? c[3] : c[2]) : iso;
    }

    function render() {
      var t = TXT[lang()];
      var lay = layout(data && data.periods && data.periods[period], names);
      if (!lay || lay.total < 1) { root.hidden = true; return; }
      while (svg.firstChild) svg.removeChild(svg.firstChild);
      lay.dots.forEach(function (d) {
        var c = document.createElementNS(SVGNS, "circle");
        c.setAttribute("class", d.kind === "city" ? "vm-city" : "vm-country");
        c.setAttribute("cx", d.x.toFixed(1));
        c.setAttribute("cy", d.y.toFixed(1));
        c.setAttribute("r", String(d.r));
        var tip = document.createElementNS(SVGNS, "title");
        tip.textContent = (d.name ? d.name + ", " : "") + countryName(d.country) + ": " + fmtNum(d.n) + " " + t.visits;
        c.appendChild(tip);
        svg.appendChild(c);
      });
      sum.textContent = t.sum(lay.total, lay.countries, period === "all");
      if (topList) {
        while (topList.firstChild) topList.removeChild(topList.firstChild);
        lay.top.forEach(function (row) {
          var li = document.createElement("li");
          li.textContent = countryName(row[0]) + " · " + fmtNum(row[1]);
          topList.appendChild(li);
        });
      }
      Array.prototype.forEach.call(tabs, function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-p") === period ? "true" : "false");
      });
      root.hidden = false;
    }

    Array.prototype.forEach.call(tabs, function (b) {
      b.addEventListener("click", function () {
        var p = b.getAttribute("data-p");
        if (p === "d30" || p === "all") { period = p; if (data) render(); }
      });
    });
    if (typeof MutationObserver === "function") {
      new MutationObserver(function () { if (data) render(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
    }

    function getJson(url) {
      return fetch(url, { credentials: "omit", cache: "default" }).then(function (r) {
        if (!r.ok) throw new Error(String(r.status));
        return r.json();
      });
    }
    var visitors = getJson("/api/visitors.json");
    var countries = getJson(new URL("assets/countries.json", document.baseURI).href).catch(function () { return {}; });
    Promise.all([visitors, countries]).then(function (res) {
      data = res[0];
      names = res[1] || {};
      render();
    }).catch(function () { root.hidden = true; });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
