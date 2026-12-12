import ForceGraph3D from "3d-force-graph";
import { forceY } from "d3-force-3d";
import SpriteText from "three-spritetext";
import * as THREE from "three";
import { Timer } from "three";

import ontology from "../ontology_f1.json";
import { onThemeChange, themeColor } from "./theme.js";

if (typeof Timer !== "function") {
  throw new Error("three must be 0.181.0 so Timer is exported");
}

const LAYER_COLORS = {
  weekend: "#2f6fdd",
  field: "#7b4fd1",
  race_craft: "#d08a1a",
  car_running: "#2e9e5b",
  car_telemetry: "#1f9fa8",
  data_lineage: "#7f93a8",
};
const LAYER_GAP = 120;
const PLANE_W = 880;
const PLANE_D = 230;
const VERB_COLORS = {
  part_of: "#6ea2ff",
  held_at: "#3dbeb6",
  races_for: "#c084fc",
  teammate_of: "#e7c15a",
  maps_to: "#f0a04a",
  compares_to: "#d4a017",
  overtakes: "#ff8a5b",
  overtaken_by: "#ff8a5b",
  impacted_by: "#e15b54",
  contextualised_by: "#7eb6ff",
  ends: "#e15b54",
  impacts: "#e15b54",
  produced_by: "#9aa7b8",
  source_of: "#9aa7b8",
  driven_by: "#c084fc",
  run_by: "#b48cf0",
  measured_on: "#5fd0a0",
  split_into: "#8fd46a",
  measured_at: "#f2d36b",
  fitted_with: "#ff9ec4",
  records: "#4fd2dc",
  boosts: "#ffb347",
  shapes: "#a3e635",
  places: "#7dd3fc",
};
const VERBS = Object.fromEntries(
  (ontology.verb_registry || []).map((verb) => [
    verb.id,
    { color: VERB_COLORS[verb.id] || "#9aa7b8", label: verb.label },
  ]),
);
const ROLE_DOTS = {
  measure: "#f0a04a",
  dimension: "#c084fc",
  time: "#6ea2ff",
  array: "#8fd46a",
};
const CARD_ROWS = 5;
const WALK_ROLES = ["fan", "journalist", "race_engineer", "technical_analyst"];
const DIM_LINK = "#3c3936";
const SAMPLES = [
  {
    question: "Where does the finish sit against the start?",
    answer: ontology.concept_registry.find((item) => item.id === "grid_to_finish").definition,
    edges: [
      { from: "SessionResult", to: "StartingGrid", verb: "compares_to" },
      { from: "StartingGrid", to: "Driver", verb: "maps_to" },
      { from: "SessionResult", to: "Driver", verb: "maps_to" },
    ],
  },
  {
    question: "How do championship points move?",
    answer: ontology.concept_registry.find((item) => item.id === "championship_delta").definition,
    edges: [
      { from: "ChampionshipDriver", to: "Driver", verb: "maps_to" },
      { from: "ChampionshipTeam", to: "Team", verb: "maps_to" },
    ],
  },
  {
    question: "How does a stint shape the laps?",
    answer: ontology.concept_registry.find((item) => item.id === "stint_performance").definition,
    edges: [
      { from: "Lap", to: "Stint", verb: "part_of" },
      { from: "Stint", to: "Driver", verb: "maps_to" },
    ],
  },
  {
    question: "How does a pit stop change the gap?",
    answer: ontology.concept_registry.find((item) => item.id === "pit_loss").definition,
    edges: [
      { from: "PitStop", to: "Stint", verb: "ends" },
      { from: "PitStop", to: "Interval", verb: "impacts" },
    ],
  },
  {
    question: "How does the weather change a lap?",
    answer: ontology.concept_registry.find((item) => item.id === "weather_context").definition,
    edges: [{ from: "Lap", to: "Weather", verb: "impacted_by" }],
  },
  {
    question: "How does race control change the place?",
    answer: ontology.concept_registry.find((item) => item.id === "incident_context").definition,
    edges: [{ from: "RaceControl", to: "Position", verb: "impacts" }],
  },
  {
    question: "How does a tyre set change lap times?",
    answer: ontology.concept_registry.find((item) => item.id === "tyre_degradation").definition,
    edges: [
      { from: "Stint", to: "TyreCompound", verb: "fitted_with" },
      { from: "PitStop", to: "TyreCompound", verb: "impacts" },
      { from: "TyreCompound", to: "Lap", verb: "impacts" },
    ],
  },
  {
    question: "Does DRS show at the speed trap?",
    answer: ontology.concept_registry.find((item) => item.id === "drs_effect").definition,
    edges: [
      { from: "CarData", to: "DRSState", verb: "records" },
      { from: "DRSState", to: "SpeedTrap", verb: "boosts" },
      { from: "Lap", to: "SpeedTrap", verb: "measured_at" },
    ],
  },
  {
    question: "Where does a driver win time in a sector?",
    answer: ontology.concept_registry.find((item) => item.id === "braking_and_throttle").definition,
    edges: [
      { from: "CarData", to: "DrivingInputs", verb: "records" },
      { from: "DrivingInputs", to: "Sector", verb: "shapes" },
      { from: "Lap", to: "Sector", verb: "split_into" },
    ],
  },
];

const banned = new Set(ontology.meta.not_types || []);
const entities = ontology.entities.filter((entity) => !banned.has(entity.table));
const byId = new Map(entities.map((entity) => [entity.id, entity]));
const edges = ontology.edges.filter(
  (edge) => VERBS[edge.verb] && byId.has(edge.from) && byId.has(edge.to),
);

const topY = ((ontology.layers.length - 1) * LAYER_GAP) / 2;
const layers = ontology.layers.map((layer, index) => ({
  id: layer.id,
  label: layer.label,
  color: LAYER_COLORS[layer.id] || "#7f93a8",
  y: topY - index * LAYER_GAP,
  entities: entities.filter((entity) => entity.group === layer.id),
}));
const layerById = new Map(layers.map((layer) => [layer.id, layer]));

let activePersonality = null;
let answerHighlight = null;
let answerText = "";
let graph;
let cameraReady = false;
let ontologyMounted = false;
const decor = new THREE.Group();
const pointer = { x: 16, y: 16 };

const traversalEl = document.getElementById("traversal");
const tip = document.getElementById("tip");
const answerEl = document.getElementById("answer");
const askStatus = document.getElementById("ask-status");
const walkStatus = document.getElementById("walk-status");

function edgeKey(edge) {
  return `${edge.from}|${edge.verb}|${edge.to}`;
}

function personalityHighlight(id) {
  const role = ontology.role_registry.find((item) => item.id === id);
  const excluded = new Set(role.excluded || []);
  const walked = edges.filter((edge) => (edge.roles || []).includes(id));
  const touched = new Set([...(role.entry_points || []), ...walked.flatMap((edge) => [edge.from, edge.to])]);
  return {
    entities: new Set([...touched].filter((entity) => !excluded.has(entity))),
    edges: new Set(walked.map(edgeKey)),
  };
}

function currentHighlight() {
  if (answerHighlight) return answerHighlight;
  if (activePersonality) return personalityHighlight(activePersonality);
  return null;
}

function lighten(hex, amount) {
  const color = new THREE.Color(hex);
  color.lerp(new THREE.Color("#ffffff"), amount);
  return color;
}

function mix(hex, other, amount) {
  const color = new THREE.Color(hex);
  color.lerp(new THREE.Color(other), amount);
  return `#${color.getHexString()}`;
}

function badgeText(entity) {
  return String(entity.table).replace(/^openf1_/, "");
}

function roundRect(ctx, x, y, width, height, radius) {
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + width, y, x + width, y + height, radius);
  ctx.arcTo(x + width, y + height, x, y + height, radius);
  ctx.arcTo(x, y + height, x, y, radius);
  ctx.arcTo(x, y, x + width, y, radius);
  ctx.closePath();
}

function isEmpty(entity) {
  return entity.status === "empty" || /empty/i.test(entity.data?.availability || "");
}

function cardRows(entity) {
  const details = (entity.attribute_details || []).filter((item) => item.role !== "key");
  const rows = details.slice(0, CARD_ROWS).map((item) => ({
    name: item.name,
    unit: item.unit || "",
    color: ROLE_DOTS[item.role] || "#9a948c",
  }));
  if (details.length > CARD_ROWS) {
    rows.push({ name: `+${details.length - CARD_ROWS} more`, unit: "", color: null });
  }
  return rows;
}

function cardMetrics(entity) {
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  ctx.font = "600 22px Avenir Next, Segoe UI, sans-serif";
  const nameW = ctx.measureText(entity.id).width;
  ctx.font = "14px Avenir Next, Segoe UI, sans-serif";
  const badgeW = ctx.measureText(badgeText(entity)).width + 16;
  const noteW = isEmpty(entity) ? ctx.measureText("Table exists, no rows.").width : 0;
  ctx.font = "13px Avenir Next, Segoe UI, sans-serif";
  const rows = cardRows(entity);
  const rowW = rows.reduce(
    (widest, row) => Math.max(widest, ctx.measureText(row.name).width + ctx.measureText(row.unit).width + 34),
    0,
  );
  const pixelW = Math.ceil(Math.max(nameW, badgeW, noteW, rowW) + 28);
  const pixelH = (isEmpty(entity) ? 86 : 62) + (rows.length ? rows.length * 17 + 8 : 0);
  return { pixelW, pixelH };
}

function cardLayouts(layerEntities) {
  const measured = layerEntities.map((entity) => ({ entity, ...cardMetrics(entity) }));
  const gap = 16;
  const scale = 0.78;
  let total = measured.reduce((sum, item) => sum + item.pixelW * scale, 0) + gap * (measured.length - 1);
  const fit = total > PLANE_W - 48 ? (PLANE_W - 48) / total : 1;
  total *= fit;
  let cursor = -total / 2;
  return measured.map((item) => {
    const width = item.pixelW * scale * fit;
    const height = item.pixelH * scale * fit;
    const x = cursor + width / 2;
    cursor += width + gap * fit;
    return { entity: item.entity, x, z: 0, width, height, pixelW: item.pixelW, pixelH: item.pixelH };
  });
}

function makeCard(layout, color, lit) {
  const { entity, pixelW, pixelH, width, height } = layout;
  const empty = isEmpty(entity);
  const ratio = 2;
  const canvas = document.createElement("canvas");
  canvas.width = pixelW * ratio;
  canvas.height = pixelH * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.clearRect(0, 0, pixelW, pixelH);
  ctx.globalAlpha = lit ? 1 : 0.22;
  roundRect(ctx, 2, 2, pixelW - 4, pixelH - 4, 8);
  ctx.fillStyle = themeColor("--card-fill");
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = empty ? mix(color, "#9a948c", 0.45) : color;
  if (empty) ctx.setLineDash([7, 5]);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.font = "600 22px Avenir Next, Segoe UI, sans-serif";
  ctx.fillStyle = empty ? themeColor("--card-muted") : themeColor("--card-ink");
  ctx.fillText(entity.id, 12, 28);
  const badge = badgeText(entity);
  ctx.font = "14px Avenir Next, Segoe UI, sans-serif";
  const badgeW = ctx.measureText(badge).width + 12;
  roundRect(ctx, 12, 36, badgeW, 18, 8);
  ctx.fillStyle = empty ? mix(color, "#6d675f", 0.55) : color;
  ctx.globalAlpha = lit ? 0.9 : 0.22;
  ctx.fill();
  ctx.globalAlpha = lit ? 1 : 0.22;
  ctx.fillStyle = "#191A1A";
  ctx.fillText(badge, 18, 49);
  if (empty) {
    ctx.fillStyle = themeColor("--card-muted");
    ctx.fillText("Table exists, no rows.", 12, 74);
  }
  ctx.font = "13px Avenir Next, Segoe UI, sans-serif";
  let rowY = (empty ? 86 : 62) + 10;
  for (const row of cardRows(entity)) {
    if (row.color) {
      ctx.beginPath();
      ctx.arc(17, rowY - 4, 3.5, 0, Math.PI * 2);
      ctx.fillStyle = row.color;
      ctx.fill();
    }
    ctx.fillStyle = empty ? themeColor("--card-muted") : themeColor("--card-ink");
    ctx.fillText(row.name, 26, rowY);
    if (row.unit) {
      ctx.fillStyle = themeColor("--card-muted");
      ctx.fillText(row.unit, pixelW - 12 - ctx.measureText(row.unit).width, rowY);
    }
    rowY += 17;
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  const material = new THREE.SpriteMaterial({ map: texture, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(material);
  sprite.scale.set(width, height, 1);
  sprite.renderOrder = 2;
  return sprite;
}

function makeSlab(color, lit) {
  const group = new THREE.Group();
  const geometry = new THREE.BoxGeometry(PLANE_W, 6, PLANE_D);
  const material = new THREE.MeshBasicMaterial({
    color,
    transparent: true,
    opacity: lit ? 0.22 : 0.07,
    depthWrite: false,
  });
  const mesh = new THREE.Mesh(geometry, material);
  const edges = new THREE.LineSegments(
    new THREE.EdgesGeometry(geometry),
    new THREE.LineBasicMaterial({
      color: lighten(color, 0.55),
      transparent: true,
      opacity: lit ? 1 : 0.28,
    }),
  );
  group.add(mesh, edges);
  return group;
}

function makeLayerLabel(text, lit) {
  const sprite = new SpriteText(text);
  sprite.color = lit ? themeColor("--label") : themeColor("--label-dim");
  sprite.textHeight = 7;
  sprite.fontWeight = "600";
  sprite.fontFace = "Avenir Next, Segoe UI, sans-serif";
  sprite.center.set(0, 0.5);
  sprite.material.depthWrite = false;
  sprite.renderOrder = 3;
  return sprite;
}

function cornerLocal() {
  return new THREE.Vector3(-PLANE_W / 2 + 18, 18, PLANE_D / 2 - 8);
}

function disposeObject(object) {
  object.traverse((child) => {
    child.geometry?.dispose();
    const materials = child.material ? [].concat(child.material) : [];
    for (const material of materials) {
      material.map?.dispose();
      material.dispose();
    }
  });
}

function clearDecor() {
  for (const child of [...decor.children]) {
    decor.remove(child);
    disposeObject(child);
  }
}

function syncDecor(highlight) {
  clearDecor();
  for (const layer of layers) {
    const lit = !highlight || layer.entities.some((entity) => highlight.entities.has(entity.id));
    const slab = makeSlab(layer.color, lit);
    slab.position.set(0, layer.y, 0);
    const label = makeLayerLabel(layer.label, lit);
    const corner = cornerLocal();
    label.position.set(corner.x, layer.y + corner.y, corner.z);
    decor.add(slab, label);
  }
}

function nodeObject(node) {
  const layer = layerById.get(node.layerId);
  return makeCard(node.layout, layer.color, node.lit);
}

function linkObject(link) {
  const sprite = new SpriteText(link.label);
  sprite.color = link.lit ? themeColor("--label") : themeColor("--link-dim");
  sprite.textHeight = 6.5;
  sprite.fontFace = "Avenir Next, Segoe UI, sans-serif";
  sprite.material.depthWrite = false;
  sprite.renderOrder = 4;
  return sprite;
}

function placeLinkLabel(sprite, coords, link) {
  const along = link.self ? 0.5 : 0.62;
  const mid = link.__curve
    ? link.__curve.getPoint(along)
    : {
        x: coords.start.x + (coords.end.x - coords.start.x) * along,
        y: coords.start.y + (coords.end.y - coords.start.y) * along,
        z: coords.start.z + (coords.end.z - coords.start.z) * along,
      };
  sprite.position.set(mid.x, mid.y + (link.self ? 8 : 4), mid.z);
}

function joinText(edge) {
  const pairs = Object.entries(edge.join || {}).map(([from, to]) => `${from} = ${to}`);
  if (edge.range_condition) pairs.push(edge.range_condition);
  if (edge.condition) pairs.push(edge.condition);
  if (edge.temporal_match?.strategy) pairs.push(edge.temporal_match.strategy);
  if (edge.match) pairs.push(edge.match);
  if (edge.constraint) pairs.push(edge.constraint);
  return pairs.join("; ");
}

function buildGraph() {
  const highlight = currentHighlight();
  const nodes = [];
  for (const layer of layers) {
    for (const layout of cardLayouts(layer.entities)) {
      nodes.push({
        id: layout.entity.id,
        kind: "card",
        layerId: layer.id,
        entity: layout.entity,
        layout,
        planeY: layer.y,
        lit: !highlight || highlight.entities.has(layout.entity.id),
        x: layout.x,
        y: layer.y,
        z: layout.z,
        fx: layout.x,
        fy: layer.y,
        fz: layout.z,
      });
    }
  }

  const links = edges.map((edge) => {
    const lit = !highlight || highlight.edges.has(edgeKey(edge));
    return {
      source: edge.from,
      target: edge.to,
      self: edge.from === edge.to,
      edges: [edge],
      label: VERBS[edge.verb].label,
      color: lit ? VERBS[edge.verb].color : DIM_LINK,
      lit,
    };
  });
  return { nodes, links };
}

function bindForces() {
  graph.d3Force("y", forceY((node) => node.planeY).strength(1.2));
  const charge = graph.d3Force("charge");
  if (charge) charge.strength(0);
  const link = graph.d3Force("link");
  if (link) link.strength(0);
}

function render() {
  const highlight = currentHighlight();
  const camera = cameraReady ? graph.camera().position.clone() : null;
  const target = cameraReady ? graph.controls().target.clone() : null;
  graph.graphData(buildGraph());
  bindForces();
  syncDecor(highlight);
  if (cameraReady) {
    graph.cameraPosition(
      { x: camera.x, y: camera.y, z: camera.z },
      { x: target.x, y: target.y, z: target.z },
      0,
    );
  } else {
    graph.cameraPosition({ x: 0, y: 420, z: 1040 }, { x: 0, y: 0, z: 0 }, 0);
    cameraReady = true;
  }
  paintWalkStatus();
}

function hideTip() {
  tip.hidden = true;
  tip.replaceChildren();
}

function showTip(lines) {
  tip.replaceChildren();
  lines.forEach((line, index) => {
    const paragraph = document.createElement("p");
    paragraph.textContent = line.text;
    if (line.meta || index > 0) paragraph.className = "meta";
    tip.appendChild(paragraph);
  });
  tip.hidden = false;
  const left = Math.min(pointer.x + 14, window.innerWidth - tip.offsetWidth - 12);
  const top = Math.min(pointer.y + 14, window.innerHeight - tip.offsetHeight - 12);
  tip.style.left = `${Math.max(8, left)}px`;
  tip.style.top = `${Math.max(8, top)}px`;
}

function onNodeHover(node) {
  if (!node || node.kind !== "card") {
    hideTip();
    return;
  }
  const entity = node.entity;
  showTip([
    { text: entity.description },
    { text: entity.table, meta: true },
    { text: entity.key, meta: true },
    ...attributeLines(entity),
  ]);
}

const ROLE_HEADINGS = [
  ["measure", "Measures"],
  ["dimension", "Dimensions"],
  ["time", "Time"],
  ["array", "Arrays"],
];

function attributeLines(entity) {
  const details = (entity.attribute_details || []).filter((item) => item.role !== "key");
  const lines = [];
  for (const [role, heading] of ROLE_HEADINGS) {
    const names = details
      .filter((item) => item.role === role)
      .map((item) => (item.unit ? `${item.name} (${item.unit})` : item.name));
    if (names.length) lines.push({ text: `${heading}: ${names.join(", ")}`, meta: true });
  }
  const derived = (entity.data?.derived_measures || []).map((item) => item.name);
  if (derived.length) lines.push({ text: `Derived: ${derived.join(", ")}`, meta: true });
  return lines;
}

function walkLine(edge) {
  return `${edge.from} ${VERBS[edge.verb].label} ${edge.to}`;
}

function onLinkHover(link) {
  if (!link) {
    hideTip();
    return;
  }
  showTip(
    link.edges.flatMap((edge) => [
      { text: walkLine(edge) },
      { text: joinText(edge), meta: true },
    ]),
  );
}

function paintWalks() {
  for (const button of document.querySelectorAll("#walks button")) {
    button.setAttribute("aria-pressed", button.dataset.id === activePersonality ? "true" : "false");
  }
}

function paintWalkStatus() {
  if (answerHighlight && activePersonality) {
    const role = ontology.role_registry.find((item) => item.id === activePersonality);
    walkStatus.textContent = `Answer inside the ${role.label} walk`;
    return;
  }
  if (answerHighlight) {
    walkStatus.textContent = "Answer";
    return;
  }
  if (activePersonality) {
    const role = ontology.role_registry.find((item) => item.id === activePersonality);
    const lit = personalityHighlight(activePersonality);
    walkStatus.textContent = `${role.label}: ${role.brief} Lights ${lit.entities.size} of ${entities.length} types and ${lit.edges.size} links.`;
    return;
  }
  walkStatus.textContent = "All types. Pick a reader to see the part of the map they use.";
}

function paintAnswer() {
  answerEl.textContent = answerText;
}

function paintTraversal(edgeList) {
  traversalEl.replaceChildren();
  for (const edge of edgeList) {
    const item = document.createElement("li");
    item.textContent = walkLine(edge);
    traversalEl.appendChild(item);
  }
}

function showWalk(answer, edgeList) {
  answerText = answer;
  const names = new Set();
  for (const edge of edgeList) {
    names.add(edge.from);
    names.add(edge.to);
  }
  answerHighlight = {
    entities: names,
    edges: new Set(edgeList.map(edgeKey)),
  };
  activePersonality = null;
  paintWalks();
  paintAnswer();
  paintTraversal(edgeList);
  render();
}

function initWalks() {
  const host = document.getElementById("walks");
  for (const role of ontology.role_registry.filter((item) => WALK_ROLES.includes(item.id))) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "walk-card";
    button.dataset.id = role.id;
    const name = document.createElement("strong");
    name.textContent = role.label;
    const question = document.createElement("span");
    question.className = "walk-question";
    question.textContent = role.core_question;
    const uses = document.createElement("span");
    uses.className = "walk-uses";
    uses.textContent = role.uses || "";
    button.append(name, question, uses);
    button.addEventListener("click", () => {
      activePersonality = activePersonality === role.id ? null : role.id;
      answerHighlight = null;
      answerText = "";
      paintAnswer();
      paintTraversal([]);
      paintWalks();
      render();
    });
    host.appendChild(button);
  }
  paintWalks();
}

function initSamples() {
  const host = document.getElementById("samples");
  for (const sample of SAMPLES) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = sample.question;
    button.addEventListener("click", () => {
      document.getElementById("question").value = sample.question;
      askStatus.textContent = "";
      showWalk(sample.answer, sample.edges);
    });
    host.appendChild(button);
  }
}

function initGraph() {
  graph = ForceGraph3D()(document.getElementById("graph"))
    .backgroundColor(themeColor("--bg"))
    .showNavInfo(false)
    .enableNodeDrag(false)
    .nodeLabel("")
    .linkLabel("")
    .nodeThreeObject(nodeObject)
    .nodeThreeObjectExtend(false)
    .linkThreeObject(linkObject)
    .linkThreeObjectExtend(true)
    .linkPositionUpdate(placeLinkLabel)
    .linkCurvature((link) => (link.self ? 0.55 : 0))
    .linkColor((link) => link.color)
    .linkWidth(0.7)
    .linkOpacity(0.95)
    .linkDirectionalArrowLength(8)
    .linkDirectionalArrowRelPos(1)
    .linkDirectionalArrowColor((link) => link.color)
    .onNodeHover(onNodeHover)
    .onLinkHover(onLinkHover);

  graph.scene().add(decor);
  const controls = graph.controls();
  const yawAxis = new THREE.Vector3(0, 1, 0);
  const yawOffset = new THREE.Vector3();
  let rotating = true;
  let lastYaw = performance.now();
  graph.onEngineTick(() => {
    if (!rotating) return;
    const now = performance.now();
    const dt = Math.min(0.05, (now - lastYaw) / 1000);
    lastYaw = now;
    if (dt <= 0) return;
    const camera = graph.camera();
    yawOffset.copy(camera.position).sub(controls.target);
    yawOffset.applyAxisAngle(yawAxis, 0.08 * dt);
    camera.position.copy(controls.target).add(yawOffset);
    camera.lookAt(controls.target);
  });
  const view = document.getElementById("graph");
  controls.addEventListener("start", () => {
    rotating = false;
  });
  let dragOrigin = null;
  view.addEventListener("pointerdown", (event) => {
    dragOrigin = { x: event.clientX, y: event.clientY };
  });
  view.addEventListener("pointermove", (event) => {
    if (!dragOrigin || (event.buttons & 1) === 0) return;
    const dx = event.clientX - dragOrigin.x;
    const dy = event.clientY - dragOrigin.y;
    if (dx * dx + dy * dy > 9) rotating = false;
  });
  window.addEventListener("pointermove", (event) => {
    pointer.x = event.clientX;
    pointer.y = event.clientY;
    if (!tip.hidden) {
      tip.style.left = `${Math.min(pointer.x + 14, window.innerWidth - 340)}px`;
      tip.style.top = `${Math.min(pointer.y + 14, window.innerHeight - 160)}px`;
    }
  });
  render();
}

document.getElementById("ask-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = document.getElementById("question").value.trim();
  if (!question) return;
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  askStatus.textContent = "Asking…";
  try {
    const response = await fetch("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, personality: activePersonality }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "The question failed");
    answerText = data.answer || "";
    const returned = data.edges || [];
    answerHighlight = {
      entities: new Set([...(data.entities || []), ...returned.flatMap((edge) => [edge.from, edge.to])]),
      edges: new Set(returned.map(edgeKey)),
    };
    askStatus.textContent = "";
    activePersonality = null;
    paintWalks();
    paintAnswer();
    paintTraversal(returned);
    render();
  } catch (error) {
    askStatus.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

export function resizeOntology() {
  if (!graph) return;
  const box = document.getElementById("graph").getBoundingClientRect();
  if (box.width > 0 && box.height > 0) {
    graph.width(box.width).height(box.height);
  }
}

onThemeChange(() => {
  if (!graph) return;
  graph.backgroundColor(themeColor("--bg"));
  render();
});

export function mountOntology() {
  if (ontologyMounted) {
    resizeOntology();
    return;
  }
  ontologyMounted = true;
  initWalks();
  initSamples();
  initGraph();
  requestAnimationFrame(resizeOntology);
}
