// Installer download count on the home page. The stats worker reads the GitHub release counts every hour and
// publishes them in /api/installs.json (same origin, so the page's connect-src 'self' stays). Hidden on any error.
(function () {
  "use strict";
  var els = document.querySelectorAll("[data-dl-count]");
  if (!els.length || !window.fetch) return;
  function fmt(n, lang) {
    try { return new Intl.NumberFormat("en-US").format(n); } catch (e) { return String(n); }
  }
  // no-cache: the browser asks again each visit (the zone would otherwise keep it 4 hours)
  fetch("/api/installs.json", { credentials: "omit", cache: "no-cache" })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (d) {
      var t = d && d.downloads && d.downloads.total;
      if (typeof t !== "number" || t < 1) return;
      Array.prototype.forEach.call(els, function (el) {
        var en = el.querySelector("[data-l=en] b"), ar = el.querySelector("[data-l=ar] b");
        if (en) en.textContent = fmt(t, "en");
        if (ar) ar.textContent = fmt(t, "ar");
        el.hidden = false;
      });
    })
    .catch(function () {});
})();
