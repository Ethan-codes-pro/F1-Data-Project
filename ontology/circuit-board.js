const SECTOR_COLORS = {
  1: "#e23b3b",
  2: "#3b82f6",
  3: "#f0d020",
};

export function renderTimeline(meetings) {
  const list = document.getElementById("timeline");
  if (!list) return;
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

function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

function formatSector(value) {
  if (typeof value !== "number") return "—";
  return `${value.toFixed(3)}s`;
}

function sectorCardText(sector) {
  const laps = sector.race_laps || 0;
  const lapWord = laps === 1 ? "lap" : "laps";
  const who = (sector.quali_drivers || []).join(", ") || "—";
  return [
    `Race average ${formatSector(sector.race_average)} (${laps} ${lapWord})`,
    `Qualifying best ${formatSector(sector.quali_best)} — ${who}`,
  ].join("\n");
}

function svgBox(svg) {
  const view = svg.viewBox.baseVal;
  if (view && view.width && view.height) {
    return { x: view.x, y: view.y, width: view.width, height: view.height };
  }
  const parts = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
  if (parts.length !== 4 || parts.some((value) => Number.isNaN(value))) return null;
  return { x: parts[0], y: parts[1], width: parts[2], height: parts[3] };
}

function placeSectorCard(map, svg, card, points) {
  const box = svgBox(svg);
  const width = svg.clientWidth;
  const height = svg.clientHeight;
  if (!box || !width || !height) return;
  const mid = points[Math.floor((points.length - 1) / 2)];
  const x = ((mid[0] - box.x) / box.width) * width;
  const y = ((-mid[1] - box.y) / box.height) * height;
  card.hidden = false;
  const cardWidth = card.offsetWidth;
  const cardHeight = card.offsetHeight;
  let left = x - cardWidth / 2;
  let top = y - cardHeight - 10;
  if (top < 4) top = Math.min(y + 12, height - cardHeight - 4);
  left = Math.max(4, Math.min(left, width - cardWidth - 4));
  top = Math.max(4, Math.min(top, height - cardHeight - 4));
  card.style.left = `${left}px`;
  card.style.top = `${top}px`;
}

function angleDiff(a, b) {
  let delta = a - b;
  delta = ((delta + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
  return Math.abs(delta);
}

function heading(a, b) {
  return Math.atan2(b[1] - a[1], b[0] - a[0]);
}

function outlinePoints(sectors) {
  const points = [];
  for (const sector of sectors) {
    for (const point of sector.points || []) {
      const last = points[points.length - 1];
      if (last && last[0] === point[0] && last[1] === point[1]) continue;
      points.push(point);
    }
  }
  return points;
}

function medianStep(points) {
  const steps = [];
  for (let index = 1; index < points.length; index += 1) {
    const step = Math.hypot(points[index][0] - points[index - 1][0], points[index][1] - points[index - 1][1]);
    if (step > 0) steps.push(step);
  }
  steps.sort((a, b) => a - b);
  return steps[Math.floor(steps.length / 2)] || 1;
}

function startFinishLine(points, length) {
  const origin = points[0];
  const ahead = points[Math.min(4, points.length - 1)];
  const dx = ahead[0] - origin[0];
  const dy = ahead[1] - origin[1];
  const distance = Math.hypot(dx, dy) || 1;
  const half = length / 2;
  const nx = -dy / distance;
  const ny = dx / distance;
  return [
    [origin[0] + nx * half, origin[1] + ny * half],
    [origin[0] - nx * half, origin[1] - ny * half],
  ];
}

function pitLane(points, step) {
  if (points.length < 8) return [];
  const origin = heading(points[0], points[Math.min(6, points.length - 1)]);
  const limit = Math.max(4, Math.floor(points.length * 0.16));
  let forward = 0;
  while (forward < limit && forward < points.length - 1) {
    if (angleDiff(heading(points[forward], points[forward + 1]), origin) > 0.4) break;
    forward += 1;
  }
  let back = points.length - 1;
  const floor = Math.max(forward + 2, points.length - 1 - limit);
  while (back > floor) {
    if (angleDiff(heading(points[back - 1], points[back]), origin) > 0.4) break;
    back -= 1;
  }
  const straight = points.slice(back).concat(points.slice(0, forward + 1));
  if (straight.length < 2) return [];
  const mid = straight[Math.floor(straight.length / 2)];
  const after = straight[Math.min(straight.length - 1, Math.floor(straight.length / 2) + 3)];
  const dx = after[0] - mid[0];
  const dy = after[1] - mid[1];
  const distance = Math.hypot(dx, dy) || 1;
  const leftX = -dy / distance;
  const leftY = dx / distance;
  let centerX = 0;
  let centerY = 0;
  for (const point of points) {
    centerX += point[0];
    centerY += point[1];
  }
  centerX /= points.length;
  centerY /= points.length;
  const towardCenter = (centerX - mid[0]) * leftX + (centerY - mid[1]) * leftY;
  const side = towardCenter > 0 ? -1 : 1;
  return straight.map((point, index) => {
    const previous = straight[Math.max(0, index - 1)];
    const next = straight[Math.min(straight.length - 1, index + 1)];
    const stepX = next[0] - previous[0];
    const stepY = next[1] - previous[1];
    const span = Math.hypot(stepX, stepY) || 1;
    return [
      point[0] + side * (-stepY / span) * step * 9,
      point[1] + side * (stepX / span) * step * 9,
    ];
  });
}

function polyline(points, className, label) {
  const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  line.setAttribute("points", points.map(([x, y]) => `${x},${-y}`).join(" "));
  line.setAttribute("class", className);
  line.setAttribute("aria-label", label);
  return line;
}

function drawSectors(map, race, sectors) {
  const outline = outlinePoints(sectors);
  const step = medianStep(outline);
  const finish = outline.length > 1 ? startFinishLine(outline, step * 16) : [];
  const pit = pitLane(outline, step);
  const samples = sectors.flatMap((sector) => sector.points || []).concat(finish, pit);
  const xs = samples.map((point) => point[0]);
  const ys = samples.map((point) => point[1]);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const pad = Math.max(maxX - minX, maxY - minY, 1) * 0.04;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `${minX - pad} ${-maxY - pad} ${maxX - minX + pad * 2} ${maxY - minY + pad * 2}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", race.circuit_short_name || race.meeting_name || "Circuit");
  const card = document.createElement("p");
  card.className = "sector-card";
  card.hidden = true;
  if (pit.length > 1) svg.appendChild(polyline(pit, "pit-lane", "Pit lane"));
  for (const sector of sectors) {
    const points = sector.points || [];
    if (points.length < 2) continue;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    line.setAttribute("points", points.map(([x, y]) => `${x},${-y}`).join(" "));
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", SECTOR_COLORS[sector.sector] || "#f4f1ea");
    line.setAttribute("stroke-width", "6");
    line.setAttribute("stroke-linejoin", "round");
    line.setAttribute("stroke-linecap", "round");
    line.setAttribute("vector-effect", "non-scaling-stroke");
    line.style.cursor = "pointer";
    line.setAttribute("aria-label", `Sector ${sector.sector}`);
    line.addEventListener("mouseenter", () => {
      card.textContent = sectorCardText(sector);
      placeSectorCard(map, svg, card, points);
    });
    line.addEventListener("mouseleave", () => {
      card.hidden = true;
    });
    svg.appendChild(line);
  }
  if (finish.length > 1) svg.appendChild(polyline(finish, "finish-line", "Start finish"));
  map.append(svg, card);
}

export function renderRace(race) {
  const map = document.getElementById("circuit-map");
  const note = document.getElementById("circuit-note");
  const finish = document.getElementById("finish");
  const finishNote = document.getElementById("finish-note");
  if (!map || !finish) return;
  map.replaceChildren();
  const sectors = Array.isArray(race?.sectors) ? race.sectors : [];
  const drawn = sectors.some((sector) => (sector.points || []).length > 1);
  if (drawn) drawSectors(map, race || {}, sectors);
  else if (race?.image) {
    const image = document.createElement("img");
    image.src = race.image;
    image.alt = race.circuit_short_name || race.meeting_name || "Circuit";
    map.appendChild(image);
  }
  const place = [race?.circuit_short_name, race?.meeting_name].filter(Boolean).join(" · ");
  if (note) note.textContent = drawn || race?.image ? place : (place || "No circuit map for this race.");
  finish.replaceChildren();
  if (finishNote) finishNote.textContent = race?.finish_note || "";
  for (const row of race?.finish || []) {
    const item = document.createElement("li");
    const placeLabel = row.status || (row.position == null ? "—" : String(row.position));
    item.textContent = `${placeLabel} ${row.full_name}`;
    finish.appendChild(item);
  }
}
