const statusEl = document.getElementById("news-status");
const listEl = document.getElementById("news-list");
let loaded = false;

function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

function metaLine(story) {
  const drivers = (story.drivers || []).join(" · ");
  return [story.race, story.team, drivers, story.topic].filter(Boolean).join(" · ");
}

function render(stories) {
  listEl.replaceChildren();
  if (!stories.length) {
    const empty = document.createElement("p");
    empty.className = "note";
    empty.textContent = "No stories right now.";
    listEl.appendChild(empty);
    return;
  }
  for (const story of stories) {
    const card = document.createElement("article");
    card.className = "card";
    const heading = document.createElement("h2");
    heading.textContent = story.headline || "Story";
    const meta = document.createElement("p");
    meta.className = "news-meta";
    const when = formatDate(story.published_at);
    meta.textContent = [metaLine(story), when].filter(Boolean).join(" · ");
    card.append(heading, meta);
    if (story.body) {
      const body = document.createElement("p");
      body.textContent = story.body;
      card.appendChild(body);
    }
    if (story.source_url) {
      const link = document.createElement("a");
      link.href = story.source_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = story.source_name ? `Source: ${story.source_name}` : "Source";
      card.appendChild(link);
    } else if (story.source_name) {
      const source = document.createElement("p");
      source.className = "news-meta";
      source.textContent = story.source_name;
      card.appendChild(source);
    }
    listEl.appendChild(card);
  }
}

async function load() {
  statusEl.textContent = "Loading news…";
  statusEl.classList.remove("error");
  try {
    const response = await fetch("/news?limit=5");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load news");
    statusEl.textContent = "";
    render(data.stories || []);
    loaded = true;
  } catch (error) {
    statusEl.textContent = error.message;
    statusEl.classList.add("error");
  }
}

export function startNews() {
  document.getElementById("news-refresh").addEventListener("click", load);
  return {
    open() {
      if (!loaded) load();
    },
  };
}
