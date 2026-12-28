// The ERP menu on the admin pages. Escape, the cross, or a tap beside the menu closes it.
(function () {
  var menu = document.getElementById("amMenu"), open = document.getElementById("amMenuBtn");
  if (!menu || !open) return;
  open.addEventListener("click", function () { menu.showModal(); });
  document.getElementById("amMenuClose").addEventListener("click", function () { menu.close(); });
  menu.addEventListener("click", function (e) { if (e.target === menu) menu.close(); });
})();
