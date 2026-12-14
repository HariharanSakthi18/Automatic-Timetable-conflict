const root = document.documentElement;
const toggle = document.getElementById("theme-toggle");
const icon = toggle.querySelector(".theme-toggle-icon");
const label = toggle.querySelector(".theme-toggle-label");
const themeColor = document.querySelector('meta[name="theme-color"]');
const savedTheme = localStorage.getItem("timetable-theme");
const systemPrefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;

function applyTheme(theme) {
  const isDark = theme === "dark";
  root.dataset.theme = theme;
  toggle.setAttribute("aria-checked", String(isDark));
  icon.textContent = isDark ? "☀" : "☾";
  label.textContent = "Dark mode";
  themeColor.content = isDark ? "#07142b" : "#f5f7fb";
}

const initialTheme = savedTheme === "light" || savedTheme === "dark"
  ? savedTheme
  : systemPrefersDark ? "dark" : "light";

applyTheme(initialTheme);

toggle.addEventListener("click", () => {
  const nextTheme = root.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("timetable-theme", nextTheme);
  applyTheme(nextTheme);
});
