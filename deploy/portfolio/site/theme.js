// Runs before first paint: dark mode and language from the saved choice, else from the browser.
(function () {
  var d = document.documentElement, theme = null, lang = null;
  try {
    theme = localStorage.getItem("theme");
    lang = new URLSearchParams(location.search).get("lang") || localStorage.getItem("lang");
  } catch (e) { /* storage blocked: fall back to browser preferences */ }
  if (theme === "dark" || (!theme && matchMedia("(prefers-color-scheme: dark)").matches)) {
    d.classList.add("dark");
  }
  if (lang !== "pl" && lang !== "en") {
    lang = (navigator.language || "pl").toLowerCase().indexOf("pl") === 0 ? "pl" : "en";
  }
  if (lang === "en") { d.lang = "en"; d.classList.add("i18n-pending"); }
})();
