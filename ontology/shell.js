import { startDashboard } from "./dashboard.js";
import { mountOntology, resizeOntology } from "./main.js";

const buttons = [...document.querySelectorAll("#nav button")];
const views = {
  dashboard: document.getElementById("view-dashboard"),
  ontology: document.getElementById("view-ontology"),
};

function show(name) {
  for (const [id, view] of Object.entries(views)) {
    view.hidden = id !== name;
  }
  for (const button of buttons) {
    if (button.dataset.view === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  document.title = name === "dashboard" ? "F1 season" : "F1 ontology";
  if (name === "ontology") {
    mountOntology();
    requestAnimationFrame(resizeOntology);
  }
}

for (const button of buttons) {
  button.addEventListener("click", () => show(button.dataset.view));
}

show("dashboard");
startDashboard();
window.addEventListener("resize", () => {
  if (!views.ontology.hidden) resizeOntology();
});
