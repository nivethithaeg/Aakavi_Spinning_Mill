// Motion for the Django admin pages: staggers lists and sections, shows a loading bar while
// the next page opens, adds a ripple to buttons and flashes the row that was just saved.
// The look lives in admin-motion.css; with reduced motion only the loading bar stays.
(function () {
  function each(sel, fn) { [].forEach.call(document.querySelectorAll(sel), fn); }
  function order(sel, name, max) {
    each(sel, function (el, i) { el.style.setProperty(name || "--i", Math.min(i, max || 30)); });
  }

  order("#nav-sidebar .module, #content-main > .module, .dashboard .module", "--i", 12);
  order(".object-tools li", "--i", 10);
  order("#changelist-filter li", "--i", 30);
  order("#content-main form fieldset.module, #content-main form .inline-group, #content-main form .submit-row", "--i", 12);
  order("#result_list tbody tr, #change-history tbody tr, .delete-confirmation ul li", "--r", 25);

  // the row just added or changed: the message names it in quotes
  var msg = document.querySelector("ul.messagelist li.success");
  var name = msg && (msg.textContent.match(/[“"]([^”"]+)[”"]/) || [])[1];
  if (name) {
    each("#result_list tbody tr", function (tr) {
      var link = tr.querySelector("th a, td a");
      if (link && link.textContent.trim() === name.trim()) tr.classList.add("am-new");
    });
  }

  // loading bar while the next page opens
  var bar = document.createElement("div");
  bar.id = "amProgress";
  document.body.appendChild(bar);
  function go() { bar.classList.remove("go"); void bar.offsetWidth; bar.classList.add("go"); }
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || a.target === "_blank") return;
    var href = a.getAttribute("href");
    if (!href || href.charAt(0) === "#" || /^javascript:/i.test(href) || /[?&]export=/.test(href)) return;
    if (a.closest(".selector, .calendarbox, .clockbox, .related-widget-wrapper")) return;
    go();
  });
  document.addEventListener("submit", function (e) { if (!e.defaultPrevented) go(); });
  window.addEventListener("pageshow", function () { bar.classList.remove("go"); });

  // ripple on buttons
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: no-preference)").matches) {
    document.addEventListener("pointerdown", function (e) {
      var b = e.target.closest && e.target.closest(".submit-row input, .submit-row a, .button, input[type=submit], .object-tools a");
      if (!b || b.tagName === "INPUT") return;      // inputs cannot hold the ripple
      var r = b.getBoundingClientRect(), s = Math.max(r.width, r.height);
      var dot = document.createElement("span");
      dot.className = "am-ripple";
      dot.style.cssText = "width:" + s + "px;height:" + s + "px;left:" + (e.clientX - r.left - s / 2) + "px;top:" + (e.clientY - r.top - s / 2) + "px";
      b.appendChild(dot);
      setTimeout(function () { dot.remove(); }, 650);
    });
    // two-box pickers: flash the box that received the options
    document.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest(".selector-chooser a, .selector-chooseall, .selector-clearall");
      if (!a) return;
      var box = a.closest(".selector");
      if (!box) return;
      var toChosen = /add|chooseall/.test(a.className);
      var sel = box.querySelector(toChosen ? ".selector-chosen select" : ".selector-available select");
      if (!sel) return;
      sel.classList.remove("am-moved"); void sel.offsetWidth; sel.classList.add("am-moved");
    });
  }
})();
