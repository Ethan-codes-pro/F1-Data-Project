import Chart from "chart.js/auto";

const yearEl = document.getElementById("year");
const meetingEl = document.getElementById("meeting");
const typeEl = document.getElementById("session-type");
const statusEl = document.getElementById("dash-status");
let placesChart;
let standingsChart;
let meetingsForYear = [];

function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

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

function renderTimeline(meetings) {
  const list = document.getElementById("timeline");
  list.replaceChildren();
  if (!meetings.length) {
    const item = document.createElement("li");
    item.textContent = "No meetings for this filter.";
    list.appendChild(item);
    return;
  }
  for (const meeting of meetings) {
    const item = document.createElement("li");
    const name = document.createElement("div");
    name.textContent = meeting.meeting_name || "Meeting";
    if (meeting.is_cancelled) {
      const mark = document.createElement("span");
      mark.className = "cancelled";
      mark.textContent = " Cancelled";
      name.appendChild(mark);
    }
    const when = document.createElement("div");
    when.className = "when";
    const start = formatDate(meeting.date_start);
    const end = formatDate(meeting.date_end);
    const place = meeting.circuit_short_name || meeting.location || meeting.country_name || "";
    when.textContent = [place, start && end ? `${start} – ${end}` : start].filter(Boolean).join(" · ");
    item.append(name, when);
    list.appendChild(item);
  }
}

function renderWinners(winners, note) {
  const list = document.getElementById("winners");
  const noteEl = document.getElementById("winners-note");
  list.replaceChildren();
  noteEl.textContent = note || "";
  for (const winner of winners) {
    const item = document.createElement("li");
    item.textContent = `${winner.meeting_name}: ${winner.driver_name}`;
    list.appendChild(item);
  }
}

function drawSigned(existing, canvasId, labels, values) {
  if (existing) existing.destroy();
  const canvas = document.getElementById(canvasId);
  if (!labels.length) return null;
  return new Chart(canvas, {
    type: "bar",
    data: {
      labels,
      datasets: [{
        data: values,
        backgroundColor: values.map((value) => (value >= 0 ? "#2e9e5b" : "#e15b54")),
        borderWidth: 0,
      }],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      animation: false,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: "#b7b1a8" }, grid: { color: "#3a3834" } },
        y: { ticks: { color: "#b7b1a8" }, grid: { display: false } },
      },
    },
  });
}

function drawBar(existing, canvasId, labels, values, color) {
  if (existing) existing.destroy();
  const canvas = document.getElementById(canvasId);
  if (!labels.length) return null;
  return new Chart(canvas, {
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
}

function render(data) {
  document.getElementById("season-title").textContent = data.year ? `${data.year} season` : "Season";
  document.getElementById("count-meetings").textContent = data.counts.meetings;
  document.getElementById("count-sessions").textContent = data.counts.sessions;
  document.getElementById("count-drivers").textContent = data.counts.drivers;
  document.getElementById("count-results").textContent = data.counts.results;
  renderTimeline(data.meetings || []);

  const scored = data.round_points || [];
  const placesNote = document.getElementById("places-note");
  placesNote.textContent = scored.length
    ? (data.notes?.round_points || "Points added at the latest round.")
    : (data.notes?.round_points || "No championship rows for this filter.");
  placesChart = drawSigned(
    placesChart,
    "places-chart",
    scored.map((item) => item.full_name || `#${item.driver_number}`),
    scored.map((item) => item.points),
  );

  const standings = data.standings || [];
  document.getElementById("standings-note").textContent = data.notes?.standings || "";
  standingsChart = drawBar(
    standingsChart,
    "standings-chart",
    standings.map((item) => item.full_name || `#${item.driver_number}`),
    standings.map((item) => item.points_current || 0),
    "#d08a1a",
  );
  renderWinners(data.winners || [], data.notes?.winners || "");

  fillSelect(
    yearEl,
    (data.years || []).map((year) => ({ value: String(year), label: String(year) })),
  );
  yearEl.value = String(data.year || "");
  meetingsForYear = data.season_meetings || [];
  fillSelect(
    meetingEl,
    meetingsForYear.map((meeting) => ({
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
  for (const select of [yearEl, meetingEl, typeEl]) {
    select.addEventListener("change", () => {
      if (select === yearEl) {
        meetingEl.value = "";
        typeEl.value = "";
      }
      load();
    });
  }
  load();
}
