/* Design Uniformity: the theme, for pages with no inline scripts (DESIGN-SPEC 13). The same as the two scripts in
 * partials/theme_head.html and partials/theme_switch.html, as a file, so a Content-Security-Policy needs no hashes.
 *
 * Jinja apps: set theme_js to this file's address for every template, and both partials use it instead of their own.
 *   app.jinja_env.globals["theme_js"], or @app.context_processor: {"theme_js": url_for("static", filename="design/theme.js")}
 * Anything else: load it in <head>, before the stylesheets, and never with defer or type="module", or the wrong theme
 * flashes first. A button with data-theme-set="light", "dark" or "system" switches to it.
 *   <meta name="theme-color" content="#090b11">
 *   <script src="/static/design/theme.js" data-theme-pref="system"></script>
 */
(function () {
  var root = document.documentElement, me = document.currentScript;
  var pref = (me && me.dataset.themePref) || "system";
  try { pref = localStorage.getItem("theme") || pref; } catch (e) { /* no storage: the app's own setting */ }
  if (["light", "dark", "system"].indexOf(pref) < 0) pref = "system";
  root.dataset.themePref = pref;
  try { if (localStorage.getItem("sidebar") === "collapsed") root.dataset.sidebar = "collapsed"; } catch (e) { /* wide, then */ }
  var mq = window.matchMedia("(prefers-color-scheme: light)");
  root.dataset.theme = pref === "system" ? (mq.matches ? "light" : "dark") : pref;
  if (pref === "system") mq.addEventListener("change", function () {
    // Not for the flip a print preview makes: a reload then shuts the print dialog.
    if (window.matchMedia("print").matches || (mq.matches ? "light" : "dark") === root.dataset.theme) return;
    location.reload();
  });
  var bar = document.querySelector('meta[name="theme-color"]');
  if (bar) bar.content = root.dataset.theme === "light" ? "#f5f6fa" : "#090b11";

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-theme-set]").forEach(function (b) {
      b.setAttribute("aria-checked", String(b.dataset.themeSet === pref));
    });
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-theme-set]");
    if (!b) return;
    try { localStorage.setItem("theme", b.dataset.themeSet); } catch (err) { /* it can't be kept */ }
    location.reload();
  });
})();
