import Chart from "chart.js/auto";
import { mountCar } from "./car-model.js";
import { renderRace } from "./circuit-board.js";
import { onThemeChange, paintChart } from "./theme.js";

const yearEl = document.getElementById("year");
const meetingEl = document.getElementById("meeting");
const typeEl = document.getElementById("session-type");
const statusEl = document.getElementById("dash-status");
let standingsChart;
let carView;

function fillSelect(select, options, placeholder) {
  const current = select.value;
  select.replaceChildren();
  if (placeholder) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = placeholder;
    select.appendChild(option);
  }
  for (const item of options) {
    const option = document.createElement("option");
    option.value = item.value;
    option.textContent = item.label;
    select.appendChild(option);
  }
  if ([...select.options].some((option) => option.value === current)) select.value = current;
}

function drawBar(existing, canvasId, labels, values, color) {
  if (existing) existing.destroy();
  const canvas = document.getElementById(canvasId);
  if (!labels.length) return null;
  const chart = new Chart(canvas, {
    type: "bar",
    data: {
      labels,
      datasets: [{ data: values, backgroundColor: color, borderWidth: 0 }],
    },
    options: {
      responsive: true,
      animation: false,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: "#b7b1a8" }, grid: { display: false } },
        y: { ticks: { color: "#b7b1a8" }, grid: { color: "#3a3834" }, min: 0 },
      },
    },
  });
  paintChart(chart);
  return chart;
}

function render(data) {
  document.getElementById("season-title").textContent = data.year ? `${data.year} season` : "Season";
  document.getElementById("count-meetings").textContent = data.counts.meetings;
  document.getElementById("count-sessions").textContent = data.counts.sessions;
  document.getElementById("count-drivers").textContent = data.counts.drivers;
  document.getElementById("count-results").textContent = data.counts.results;
  renderRace(data.race);
  carView.update(data.race);

  const standings = data.standings || [];
  document.getElementById("standings-note").textContent = data.notes?.standings || "";
  standingsChart = drawBar(
    standingsChart,
    "standings-chart",
    standings.map((item) => item.full_name || `#${item.driver_number}`),
    standings.map((item) => item.points_current || 0),
    "#d08a1a",
  );

  fillSelect(
    yearEl,
    (data.years || []).map((year) => ({ value: String(year), label: String(year) })),
  );
  yearEl.value = String(data.year || "");
  fillSelect(
    meetingEl,
    (data.season_meetings || []).map((meeting) => ({
      value: String(meeting.meeting_key),
      label: meeting.meeting_name || String(meeting.meeting_key),
    })),
    "All weekends",
  );
  fillSelect(
    typeEl,
    (data.session_types || []).map((kind) => ({ value: kind, label: kind })),
    "All types",
  );
}

async function load() {
  const params = new URLSearchParams();
  if (yearEl.value) params.set("year", yearEl.value);
  if (meetingEl.value) params.set("meeting_key", meetingEl.value);
  if (typeEl.value) params.set("session_type", typeEl.value);
  statusEl.textContent = "Loading season…";
  try {
    const response = await fetch(`/overview?${params.toString()}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load the season");
    statusEl.textContent = "";
    render(data);
  } catch (error) {
    statusEl.textContent = error.message;
  }
}

export function startDashboard() {
  carView = mountCar(
    document.getElementById("car-view"),
    document.getElementById("car-note"),
    document.getElementById("car-sectors"),
  );
  yearEl.addEventListener("change", () => {
    meetingEl.value = "";
    typeEl.value = "";
    load();
  });
  meetingEl.addEventListener("change", load);
  typeEl.addEventListener("change", load);
  onThemeChange(() => paintChart(standingsChart));
  load();
}
