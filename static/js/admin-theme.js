// The admin pages follow the light / dark choice of the ERP. Loaded in the head, so the page does not flash.
(function () {
  function set(theme) {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("theme", theme); localStorage.setItem("erp-theme", theme); } catch (e) {}
  }
  var saved = null;
  try { saved = localStorage.getItem("erp-theme"); } catch (e) {}
  set(saved === "dark" ? "dark" : "light");
  // the button of the admin pages changes the ERP as well: light or dark, without Django's third state
  document.addEventListener("click", function (e) {
    if (!e.target.closest || !e.target.closest(".theme-toggle")) return;
    e.stopImmediatePropagation();
    set(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  }, true);
})();
