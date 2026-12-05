const KEY = "f1-theme";

export function themeName() {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function themeColor(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function onThemeChange(listener) {
  document.addEventListener("themechange", listener);
}

function paintSwitches() {
  const current = themeName();
  for (const button of document.querySelectorAll(".theme-switch button")) {
    button.setAttribute("aria-pressed", button.dataset.theme === current ? "true" : "false");
  }
}

export function setTheme(theme) {
  const next = theme === "light" ? "light" : "dark";
  if (themeName() === next && document.documentElement.dataset.theme === next) {
    paintSwitches();
    return;
  }
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem(KEY, next);
  } catch {
    /* private mode can block storage */
  }
  paintSwitches();
  document.dispatchEvent(new CustomEvent("themechange"));
}

export function mountThemeSwitch(host) {
  if (!host) return;
  host.classList.add("theme-switch");
  host.setAttribute("role", "group");
  host.setAttribute("aria-label", "Color mode");
  if (!host.childElementCount) {
    for (const [id, label] of [["dark", "Dark"], ["light", "Light"]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.theme = id;
      button.textContent = label;
      button.addEventListener("click", () => {
        if (themeName() !== id) setTheme(id);
      });
      host.appendChild(button);
    }
  }
  paintSwitches();
}

export function paintChart(chart) {
  if (!chart) return;
  const muted = themeColor("--muted");
  const line = themeColor("--line");
  const ink = themeColor("--ink");
  for (const scale of Object.values(chart.options.scales || {})) {
    if (scale.ticks) scale.ticks.color = muted;
    if (scale.grid && scale.grid.display !== false) scale.grid.color = line;
  }
  const labels = chart.options.plugins?.legend?.labels;
  if (labels) labels.color = ink;
  chart.update("none");
}
