import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const MODEL_URL = "/models/rb22.glb";
const CAR_LENGTH = 5.6;
const SECTOR_COLORS = ["#e23b3b", "#3b82f6", "#f0d020"];
const TRAPS = [
  { key: "i1", label: "Intermediate 1", color: SECTOR_COLORS[0], point: [0.47, 0.12, 0], anchor: [2.6, 0.9, 0] },
  { key: "i2", label: "Intermediate 2", color: SECTOR_COLORS[1], point: [0.0, 0.45, 0.28], anchor: [-0.2, 1.6, 0] },
  { key: "st", label: "Speed trap", color: SECTOR_COLORS[2], point: [-0.45, 0.95, 0], anchor: [-2.2, 2.45, 0] },
];

function box(width, height, depth, material, x, y, z) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(width, height, depth), material);
  mesh.position.set(x, y, z);
  return mesh;
}

function wheel(material, rim, x, z) {
  const group = new THREE.Group();
  const tyre = new THREE.Mesh(new THREE.CylinderGeometry(0.37, 0.37, 0.34, 28), material);
  tyre.rotation.x = Math.PI / 2;
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.36, 18), rim);
  hub.rotation.x = Math.PI / 2;
  group.add(tyre, hub);
  group.position.set(x, 0.37, z);
  return group;
}

function buildBlockCar() {
  const car = new THREE.Group();
  const front = new THREE.MeshStandardMaterial({ color: SECTOR_COLORS[0], roughness: 0.45, metalness: 0.2 });
  const middle = new THREE.MeshStandardMaterial({ color: SECTOR_COLORS[1], roughness: 0.45, metalness: 0.2 });
  const rear = new THREE.MeshStandardMaterial({ color: SECTOR_COLORS[2], roughness: 0.45, metalness: 0.2 });
  const carbon = new THREE.MeshStandardMaterial({ color: "#1d1f22", roughness: 0.6 });
  const tyre = new THREE.MeshStandardMaterial({ color: "#111111", roughness: 0.9 });
  const rim = new THREE.MeshStandardMaterial({ color: "#8a8f96", roughness: 0.3, metalness: 0.7 });

  const nose = new THREE.Mesh(new THREE.ConeGeometry(0.22, 1.5, 4), front);
  nose.rotation.z = -Math.PI / 2;
  nose.rotation.x = Math.PI / 4;
  nose.position.set(2.15, 0.32, 0);
  car.add(
    nose,
    box(0.36, 0.05, 1.9, front, 2.85, 0.14, 0),
    box(0.5, 0.22, 0.04, carbon, 2.8, 0.22, 0.95),
    box(0.5, 0.22, 0.04, carbon, 2.8, 0.22, -0.95),
    box(1.3, 0.34, 0.56, front, 1.0, 0.36, 0),
    box(1.3, 0.38, 0.62, middle, -0.2, 0.4, 0),
    box(1.5, 0.32, 0.42, middle, -0.35, 0.32, 0.5),
    box(1.5, 0.32, 0.42, middle, -0.35, 0.32, -0.5),
    box(0.62, 0.12, 0.42, carbon, 0.35, 0.6, 0),
    box(1.3, 0.42, 0.42, rear, -1.25, 0.6, 0),
    box(0.42, 0.06, 1.3, rear, -2.15, 1.08, 0),
    box(0.55, 0.62, 0.04, carbon, -2.15, 0.82, 0.66),
    box(0.55, 0.62, 0.04, carbon, -2.15, 0.82, -0.66),
    box(0.1, 0.5, 0.1, carbon, -2.0, 0.8, 0),
    box(3.9, 0.04, 0.9, carbon, -0.1, 0.12, 0),
  );
  const halo = new THREE.Mesh(new THREE.TorusGeometry(0.26, 0.035, 8, 24, Math.PI), carbon);
  halo.rotation.y = Math.PI / 2;
  halo.position.set(0.35, 0.68, 0);
  car.add(halo);
  for (const [x, z] of [
    [1.75, 0.86],
    [1.75, -0.86],
    [-1.55, 0.86],
    [-1.55, -0.86],
  ]) {
    car.add(wheel(tyre, rim, x, z));
  }
  return car;
}

// The RB22 file loads Y-up with the nose on +Z; turn it so the nose points along +X.
function fitModel(scene) {
  const upright = new THREE.Group();
  upright.add(scene);
  upright.rotation.y = Math.PI / 2;
  const fitted = new THREE.Group();
  fitted.add(upright);
  const bounds = new THREE.Box3().setFromObject(fitted);
  const size = bounds.getSize(new THREE.Vector3());
  upright.scale.setScalar(CAR_LENGTH / size.x);
  bounds.setFromObject(fitted);
  const center = bounds.getCenter(new THREE.Vector3());
  upright.position.set(-center.x, -bounds.min.y, -center.z);
  return fitted;
}

function surname(name) {
  const parts = String(name || "").split(" ");
  const last = parts[parts.length - 1] || "";
  return last === last.toUpperCase() ? last.charAt(0) + last.slice(1).toLowerCase() : last;
}

function formatSector(value) {
  return typeof value === "number" ? `${value.toFixed(3)}s` : "—";
}

export function mountCar(host, note, legend) {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
  camera.position.set(0, 2.3, 7.8);
  camera.lookAt(0, 0.85, 0);
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  host.appendChild(renderer.domElement);

  const environment = new THREE.PMREMGenerator(renderer);
  scene.environment = environment.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.add(new THREE.HemisphereLight("#ffffff", "#30343a", 1.2));
  const sun = new THREE.DirectionalLight("#ffffff", 2.0);
  sun.position.set(4, 6, 5);
  scene.add(sun);
  const floor = new THREE.Mesh(
    new THREE.CircleGeometry(3.6, 48),
    new THREE.MeshBasicMaterial({ color: "#000000", transparent: true, opacity: 0.22 }),
  );
  floor.rotation.x = -Math.PI / 2;
  scene.add(floor);

  const car = new THREE.Group();
  scene.add(car);
  let body = buildBlockCar();
  car.add(body);

  const tags = TRAPS.map((trap) => {
    const tag = document.createElement("p");
    tag.className = "car-tag";
    tag.style.borderLeftColor = trap.color;
    tag.hidden = true;
    host.appendChild(tag);
    const marker = new THREE.Mesh(
      new THREE.SphereGeometry(0.07, 16, 12),
      new THREE.MeshBasicMaterial({ color: trap.color }),
    );
    const leader = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]),
      new THREE.LineBasicMaterial({ color: trap.color }),
    );
    marker.visible = false;
    leader.visible = false;
    car.add(marker, leader);
    return { ...trap, tag, marker, leader, screen: new THREE.Vector3() };
  });

  function placeMarkers() {
    const bounds = new THREE.Box3().setFromObject(body);
    const size = bounds.getSize(new THREE.Vector3());
    for (const item of tags) {
      const [fx, fy, fz] = item.point;
      item.marker.position.set(fx * size.x, bounds.min.y + fy * size.y, fz * size.z);
      item.leader.geometry.setFromPoints([item.marker.position, new THREE.Vector3(...item.anchor)]);
    }
  }
  placeMarkers();

  new GLTFLoader().load(
    MODEL_URL,
    (gltf) => {
      car.remove(body);
      body = fitModel(gltf.scene);
      car.add(body);      placeMarkers();
    },
    undefined,
    () => {},
  );

  function resize() {
    const { width, height } = host.getBoundingClientRect();
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(host);
  resize();

  function placeTags() {
    const { width, height } = host.getBoundingClientRect();
    for (const item of tags) {
      if (item.tag.hidden) continue;
      item.screen.set(...item.anchor);
      car.localToWorld(item.screen);
      item.screen.project(camera);
      const halfWidth = item.tag.offsetWidth / 2 + 4;
      const x = ((item.screen.x + 1) / 2) * width;
      const y = ((1 - item.screen.y) / 2) * height;
      item.tag.style.left = `${Math.min(Math.max(x, halfWidth), width - halfWidth)}px`;
      item.tag.style.top = `${Math.min(Math.max(y, item.tag.offsetHeight * 1.15 + 4), height - 4)}px`;
    }
  }

  function frame(time) {
    requestAnimationFrame(frame);
    if (!host.offsetParent) return;
    car.rotation.y = -0.3 + 0.45 * Math.sin(time / 2600);
    renderer.render(scene, camera);
    placeTags();
  }
  requestAnimationFrame(frame);

  return {
    update(race) {
      const traps = race?.speed_traps || {};
      for (const item of tags) {
        const reading = traps[item.key];
        item.tag.hidden = !reading;
        item.marker.visible = Boolean(reading);
        item.leader.visible = Boolean(reading);
        if (!reading) continue;
        item.tag.replaceChildren();
        const value = document.createElement("strong");
        value.textContent = `${reading.speed} km/h`;
        const who = document.createElement("span");
        who.textContent = `${item.label} · ${surname(reading.full_name)}`;
        item.tag.append(value, who);
      }
      const top = traps.st;
      note.textContent = top
        ? `Fastest trap: ${top.full_name}, ${top.speed} km/h. Race laps, all cars.`
        : "No speed-trap readings for this race.";
      legend.replaceChildren();
      for (const [index, sector] of (race?.sector_best || []).entries()) {
        const item = document.createElement("li");
        const dot = document.createElement("span");
        dot.className = "car-dot";
        dot.style.background = SECTOR_COLORS[index];
        const who = (sector.drivers || []).map(surname).join(", ");
        item.append(dot, `S${sector.sector} ${formatSector(sector.time)}${who ? ` ${who}` : ""}`);
        legend.appendChild(item);
      }
    },
  };
}
