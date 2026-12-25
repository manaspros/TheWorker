/* global localStorage, matchMedia, document */
// Runs before the page is painted, so that a dark page never flashes white and a light one never
// flashes black. It is a file because the content security policy allows no inline script.
(function () {
  var theme = "dark";
  var large = false;
  try {
    var chosen = localStorage.getItem("theme.choice");
    if (chosen === null) {
      // An earlier page stored "system" with nobody choosing it, so only a chosen colour is taken.
      var old = localStorage.getItem("theme");
      if (old === "light" || old === "dark") localStorage.setItem("theme.choice", (chosen = old));
      localStorage.removeItem("theme");
    }
    theme = chosen || theme;
    large = localStorage.getItem("size") === "large";
  } catch {
    // A browser that keeps nothing gets the usual look.
  }
  if (theme === "system") theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  var root = document.documentElement;
  root.dataset.theme = theme;
  if (large) root.dataset.size = "large";
  document.querySelector('meta[name="color-scheme"]').content = theme;
})();
