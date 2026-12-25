// Runs before the page is painted, so that a dark page never flashes white and a light one never
// flashes black. It is a file because the content security policy allows no inline script.
(function () {
  var theme = "dark";
  var large = false;
  try {
    theme = localStorage.getItem("theme") || theme;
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
