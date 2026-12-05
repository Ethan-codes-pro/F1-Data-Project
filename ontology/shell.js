import { startDashboard } from "./dashboard.js";
import { mountOntology, resizeOntology } from "./main.js";
import { startNews } from "./news.js";
import { mountThemeSwitch } from "./theme.js";

const buttons = [...document.querySelectorAll("#nav > button[data-view]")];
const views = {
  dashboard: document.getElementById("view-dashboard"),
  ontology: document.getElementById("view-ontology"),
  news: document.getElementById("view-news"),
};
const titles = {
  dashboard: "F1 season",
  ontology: "F1 ontology",
  news: "F1 news",
};
const news = startNews();

function show(name) {
  for (const [id, view] of Object.entries(views)) {
    view.hidden = id !== name;
  }
  for (const button of buttons) {
    if (button.dataset.view === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  document.title = titles[name] || "F1";
  if (name === "ontology") {
    mountOntology();
    requestAnimationFrame(resizeOntology);
  }
  if (name === "news") news.open();
}

for (const button of buttons) {
  button.addEventListener("click", () => show(button.dataset.view));
}

mountThemeSwitch(document.getElementById("theme-switch"));
show("dashboard");
startDashboard();
window.addEventListener("resize", () => {
  if (!views.ontology.hidden) resizeOntology();
});
