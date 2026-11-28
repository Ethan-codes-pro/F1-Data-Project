import Chart from "chart.js/auto";

const ROLES = [
  { id: "fan", label: "Fan" },
  { id: "journalist", label: "Journalist" },
  { id: "race_engineer", label: "Race engineer" },
  { id: "technical_analyst", label: "Technical analyst" },
];
const CAR_ROLES = new Set(["race_engineer", "technical_analyst"]);

const yearEl = document.getElementById("year");
const meetingEl = document.getElementById("meeting");
const statusEl = document.getElementById("status");
const sessionNoteEl = document.getElementById("session-note");
const titleEl = document.getElementById("title");
const viewEl = document.getElementById("view");
const askRoleEl = document.getElementById("ask-role");
const askStatusEl = document.getElementById("ask-status");
const answerEl = document.getElementById("answer");

let role = "fan";
let driverNumber = "";
let requestId = 0;
let placesChart = null;
let pointsChart = null;
let lapChart = null;
let sectorChart = null;

function dropCharts() {
  for (const chart of [placesChart, pointsChart, lapChart, sectorChart]) {
    if (chart) chart.destroy();
  }
  placesChart = null;
  pointsChart = null;
  lapChart = null;
  sectorChart = null;
}

function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

function formatRange(start, end) {
  const from = formatDate(start);
  const to = formatDate(end);
  if (from && to) return `${from} – ${to}`;
  return from || to;
}

function formatPlaces(value) {
  if (typeof value !== "number") return "—";
  if (value > 0) return `+${value}`;
  return String(value);
}

function formatFinish(row) {
  if (row.status) return row.status;
  if (row.finish == null) return "—";
  return String(row.finish);
}

function formatLapRange(start, end) {
  if (start == null && end == null) return "—";
  if (end == null) return String(start);
  return `${start}–${end}`;
}

function formatStop(row) {
  const value = row.stop_duration ?? row.pit_duration;
  if (typeof value !== "number") return "—";
  return `${value.toFixed(1)}s`;
}

function fillSelect(select, options) {
  const current = select.value;
  select.replaceChildren();
  for (const item of options) {
    const option = document.createElement("option");
    option.value = item.value;
    option.textContent = item.label;
    select.appendChild(option);
  }
  if ([...select.options].some((option) => option.value === current)) select.value = current;
}

function paintPills() {
  for (const button of document.querySelectorAll("#pills button")) {
    button.setAttribute("aria-pressed", button.dataset.role === role ? "true" : "false");
  }
}

function card(title, note) {
  const article = document.createElement("article");
  article.className = "card";
  const heading = document.createElement("h2");
  heading.textContent = title;
  article.appendChild(heading);
  if (note) {
    const noteEl = document.createElement("p");
    noteEl.className = "note";
    noteEl.textContent = note;
    article.appendChild(noteEl);
  }
  return article;
}

function frame(id, tall) {
  const box = document.createElement("div");
  box.className = tall ? "chart-frame tall" : "chart-frame";
  const canvas = document.createElement("canvas");
  canvas.id = id;
  box.appendChild(canvas);
  return box;
}

function table(headers, rows) {
  const element = document.createElement("table");
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const header of headers) {
    const cell = document.createElement("th");
    cell.textContent = header;
    headRow.appendChild(cell);
  }
  head.appendChild(headRow);
  const body = document.createElement("tbody");
  for (const row of rows) {
    const line = document.createElement("tr");
    for (const value of row) {
      const cell = document.createElement("td");
      cell.textContent = value == null || value === "" ? "—" : String(value);
      line.appendChild(cell);
    }
    body.appendChild(line);
  }
  element.append(head, body);
  return element;
}

function chartScales(horizontal) {
  return {
    x: {
      ticks: { color: "#b7b1a8" },
      grid: horizontal ? { color: "#3a3834" } : { display: false },
    },
    y: {
      ticks: { color: "#b7b1a8" },
      grid: horizontal ? { display: false } : { color: "#3a3834" },
    },
  };
}

function drawSigned(canvasId, labels, values) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !labels.length) return null;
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
      scales: chartScales(true),
    },
  });
}

function drawBar(canvasId, labels, values, color) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !labels.length) return null;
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

function drawLaps(laps) {
  const canvas = document.getElementById("lap-chart");
  if (!canvas || !laps.length) return null;
  const byDriver = new Map();
  for (const lap of laps) {
    if (!byDriver.has(lap.driver_number)) {
      byDriver.set(lap.driver_number, { name: lap.driver_name, points: new Map() });
    }
    byDriver.get(lap.driver_number).points.set(lap.lap_number, lap.lap_duration);
  }
  const labels = [...new Set(laps.map((lap) => lap.lap_number))].sort((a, b) => a - b);
  const colors = ["#d08a1a", "#6ea2ff"];
  const datasets = [...byDriver.values()].map((series, index) => ({
    label: series.name,
    data: labels.map((lap) => (series.points.has(lap) ? series.points.get(lap) : null)),
    borderColor: colors[index % colors.length],
    backgroundColor: colors[index % colors.length],
    spanGaps: false,
    pointRadius: 0,
    borderWidth: 2,
  }));
  return new Chart(canvas, {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true,
      animation: false,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#f4f1ea" } } },
      scales: {
        x: { ticks: { color: "#b7b1a8", maxTicksLimit: 12 }, grid: { display: false } },
        y: { ticks: { color: "#b7b1a8" }, grid: { color: "#3a3834" } },
      },
    },
  });
}

function drawSectors(rows) {
  const canvas = document.getElementById("sector-chart");
  if (!canvas || !rows.length) return null;
  return new Chart(canvas, {
    type: "bar",
    data: {
      labels: rows.map((row) => row.compound),
      datasets: [
        { label: "Sector 1", data: rows.map((row) => row.sector_1), backgroundColor: "#6ea2ff" },
        { label: "Sector 2", data: rows.map((row) => row.sector_2), backgroundColor: "#d08a1a" },
        { label: "Sector 3", data: rows.map((row) => row.sector_3), backgroundColor: "#2e9e5b" },
      ],
    },
    options: {
      responsive: true,
      animation: false,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#f4f1ea" } } },
      scales: {
        x: { ticks: { color: "#b7b1a8" }, grid: { display: false } },
        y: { ticks: { color: "#b7b1a8" }, grid: { color: "#3a3834" }, min: 0 },
      },
    },
  });
}

function driverField(data) {
  if (!CAR_ROLES.has(role)) return null;
  const field = document.createElement("div");
  field.className = "driver-filter wide";
  const label = document.createElement("label");
  label.htmlFor = "driver";
  label.textContent = "Driver";
  const select = document.createElement("select");
  select.id = "driver";
  for (const driver of data.drivers || []) {
    const option = document.createElement("option");
    option.value = String(driver.driver_number);
    const name = driver.full_name || driver.name_acronym || "";
    option.textContent = name ? `${driver.driver_number} ${name}` : String(driver.driver_number);
    select.appendChild(option);
  }
  if (data.driver_number != null) {
    driverNumber = String(data.driver_number);
    select.value = driverNumber;
  }
  select.addEventListener("change", () => {
    driverNumber = select.value;
    load();
  });
  const wrap = document.createElement("div");
  wrap.append(label, select);
  field.appendChild(wrap);
  return field;
}

function renderFan(data) {
  const board = document.createElement("div");
  board.className = "board";
  const tableCard = card("Grid to finish", data.note);
  tableCard.classList.add("wide");
  const field = data.field || [];
  if (field.length) {
    tableCard.appendChild(table(
      ["Driver", "Grid", "Finish", "Places", "Passes", "Points"],
      field.map((row) => [
        row.full_name,
        row.grid ?? "—",
        formatFinish(row),
        formatPlaces(row.places),
        row.passes ?? 0,
        row.points ?? "—",
      ]),
    ));
  }
  const gained = field.filter((row) => typeof row.places === "number");
  const placesCard = card(
    "Places gained",
    gained.length ? "Grid position minus finish." : "No grid and finish pairs for this session.",
  );
  placesCard.appendChild(frame("places-chart", true));
  const standings = data.standings || [];
  const standCard = card("Championship", standings.length ? "" : "No championship rows for this session.");
  if (standings.length) {
    standCard.appendChild(table(
      ["Driver", "Position", "Points"],
      standings.map((row) => [row.full_name, row.position_current ?? "—", row.points_current ?? "—"]),
    ));
  }
  board.append(tableCard, placesCard, standCard);
  viewEl.appendChild(board);
  placesChart = drawSigned(
    "places-chart",
    gained.map((row) => row.full_name),
    gained.map((row) => row.places),
  );
}

function renderJournalist(data) {
  const meeting = data.meeting || {};
  const place = [meeting.circuit_short_name, meeting.location, meeting.country_name].filter(Boolean).join(" · ");
  const intro = card("Weekend", [place, formatRange(meeting.date_start, meeting.date_end), data.weather_line].filter(Boolean).join("\n"));
  intro.classList.add("wide");
  const notes = data.notes || {};
  const podiumCard = card("Podium", notes.podium);
  if ((data.podium || []).length) {
    podiumCard.appendChild(table(
      ["Place", "Driver"],
      data.podium.map((row) => [row.position, row.driver_name]),
    ));
  }
  const controlCard = card("Flags and safety car", notes.race_control);
  const list = document.createElement("ul");
  list.className = "timeline";
  for (const item of (data.race_control || []).slice(0, 12)) {
    const line = document.createElement("li");
    const label = item.flag || item.category || "Race control";
    line.textContent = item.message ? `${label}: ${item.message}` : label;
    list.appendChild(line);
  }
  if (list.childNodes.length) controlCard.appendChild(list);
  const points = data.round_points || [];
  const pointsCard = card("Points this round", notes.round_points);
  pointsCard.classList.add("wide");
  pointsCard.appendChild(frame("points-chart", true));
  const board = document.createElement("div");
  board.className = "board";
  board.append(intro, podiumCard, controlCard, pointsCard);
  viewEl.appendChild(board);
  pointsChart = drawBar(
    "points-chart",
    points.map((row) => row.full_name),
    points.map((row) => row.points),
    "#d08a1a",
  );
}

function renderEngineer(data) {
  const board = document.createElement("div");
  board.className = "board";
  const select = driverField(data);
  if (select) board.appendChild(select);
  const who = data.teammate
    ? `Teammate ${data.teammate.full_name || data.teammate.driver_number}`
    : "No teammate in this session.";
  const stintCard = card("Stints", (data.stints || []).length ? who : (data.note || "No stints for this driver."));
  if ((data.stints || []).length) {
    stintCard.appendChild(table(
      ["Driver", "Compound", "Laps", "Tyre age"],
      data.stints.map((row) => [
        row.driver_name,
        row.compound || "—",
        formatLapRange(row.lap_start, row.lap_end),
        row.tyre_age_at_start ?? "—",
      ]),
    ));
  }
  const pitCard = card("Pit stops", (data.pits || []).length ? "" : "No pit stops for this car.");
  if ((data.pits || []).length) {
    pitCard.appendChild(table(
      ["Driver", "Lap", "Stop"],
      data.pits.map((row) => [row.driver_name, row.lap_number ?? "—", formatStop(row)]),
    ));
  }
  const lapCard = card("Lap times", (data.laps || []).length ? "" : (data.note || "No lap times for this driver."));
  lapCard.classList.add("wide");
  lapCard.appendChild(frame("lap-chart", true));
  board.append(stintCard, pitCard, lapCard);
  viewEl.appendChild(board);
  lapChart = drawLaps(data.laps || []);
}

function renderAnalyst(data) {
  const board = document.createElement("div");
  board.className = "board";
  const select = driverField(data);
  if (select) board.appendChild(select);
  const sectorCard = card("Sector medians", data.note || data.driver?.full_name || "");
  sectorCard.classList.add("wide");
  sectorCard.appendChild(frame("sector-chart"));
  const context = card(
    "Conditions",
    [data.weather_line, data.telemetry_note].filter(Boolean).join(" "),
  );
  board.append(sectorCard, context);
  viewEl.appendChild(board);
  sectorChart = drawSectors(data.sectors || []);
}

function meetingTitle(data) {
  const meeting = data.meeting;
  if (!meeting) return data.year ? `${data.year} season` : "Season";
  const name = meeting.meeting_name || "Meeting";
  return meeting.is_cancelled ? `${name} (cancelled)` : name;
}

function sessionLine(data) {
  const session = data.session;
  const label = session
    ? [session.session_name || session.session_type, formatDate(session.date_start)].filter(Boolean).join(" · ")
    : "";
  return [label, data.session_note].filter(Boolean).join(" · ");
}

function render(data) {
  dropCharts();
  titleEl.textContent = meetingTitle(data);
  sessionNoteEl.textContent = sessionLine(data);
  askRoleEl.textContent = data.label && data.brief ? `${data.label}. ${data.brief}` : "";
  fillSelect(
    yearEl,
    (data.years || []).map((year) => ({ value: String(year), label: String(year) })),
  );
  if (data.year != null) yearEl.value = String(data.year);
  fillSelect(
    meetingEl,
    (data.season_meetings || []).map((meeting) => ({
      value: String(meeting.meeting_key),
      label: meeting.meeting_name || String(meeting.meeting_key),
    })),
  );
  if (data.meeting?.meeting_key != null) meetingEl.value = String(data.meeting.meeting_key);
  viewEl.replaceChildren();
  if (!data.session) {
    const empty = document.createElement("p");
    empty.className = "note";
    empty.textContent = data.note || data.session_note || "No session stored for this meeting.";
    viewEl.appendChild(empty);
    return;
  }
  if (role === "fan") renderFan(data);
  else if (role === "journalist") renderJournalist(data);
  else if (role === "race_engineer") renderEngineer(data);
  else renderAnalyst(data);
}

async function load() {
  const id = ++requestId;
  const params = new URLSearchParams({ role });
  if (yearEl.value) params.set("year", yearEl.value);
  if (meetingEl.value) params.set("meeting_key", meetingEl.value);
  if (CAR_ROLES.has(role) && driverNumber) params.set("driver_number", driverNumber);
  statusEl.textContent = "Loading…";
  statusEl.classList.remove("error");
  try {
    const response = await fetch(`/board?${params.toString()}`);
    const data = await response.json();
    if (id !== requestId) return;
    if (!response.ok) throw new Error(data.error || "Could not load this view");
    statusEl.textContent = "";
    render(data);
  } catch (error) {
    if (id !== requestId) return;
    statusEl.textContent = error.message;
    statusEl.classList.add("error");
  }
}

const pills = document.getElementById("pills");
for (const item of ROLES) {
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.role = item.id;
  button.textContent = item.label;
  button.addEventListener("click", () => {
    if (role === item.id) return;
    role = item.id;
    paintPills();
    load();
  });
  pills.appendChild(button);
}
paintPills();

yearEl.addEventListener("change", () => {
  meetingEl.value = "";
  driverNumber = "";
  load();
});
meetingEl.addEventListener("change", () => {
  driverNumber = "";
  load();
});

document.getElementById("ask-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = document.getElementById("question").value.trim();
  if (!question) return;
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  askStatusEl.textContent = "Asking…";
  askStatusEl.classList.remove("error");
  answerEl.textContent = "";
  const body = { question, personality: role };
  if (meetingEl.value) body.meeting_key = Number(meetingEl.value);
  if (CAR_ROLES.has(role) && driverNumber) body.driver_number = Number(driverNumber);
  try {
    const response = await fetch("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "The question failed");
    answerEl.textContent = data.answer || "";
    askStatusEl.textContent = "";
  } catch (error) {
    askStatusEl.textContent = error.message;
    askStatusEl.classList.add("error");
  } finally {
    button.disabled = false;
  }
});

load();
