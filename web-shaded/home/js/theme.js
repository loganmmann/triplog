const KEY = "triplog-theme";

export function initThemeToggle(button) {
  const root = document.documentElement;
  const show = () => button.setAttribute("aria-checked", String(root.dataset.theme === "dark"));
  show();
  button.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    show();
    try { localStorage.setItem(KEY, root.dataset.theme); } catch {}
  });
}
