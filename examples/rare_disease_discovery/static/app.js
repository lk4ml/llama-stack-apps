const CATEGORY_COLORS = {
  autoimmune_neuropathy: "#f97583",
  hereditary_neuropathy: "#79c0ff",
  motor_neuron_disease: "#d2a8ff",
  paraneoplastic_neuropathy: "#ffa657",
  hereditary_neurodegeneration: "#b392f0",
  hereditary_ataxia: "#56d4dd",
  lysosomal_storage_disease: "#7ee787",
  metal_metabolism_disorder: "#ffd33d",
  connective_tissue_disorder: "#ff7b72",
  channelopathy: "#a5d6ff",
  muscular_dystrophy: "#d8a657",
  autoimmune_neuromuscular: "#ff79c6",
  amyloidosis: "#bc8cff",
  phakomatosis: "#9ece6a",
  mitochondrial_disease: "#e3b341",
  chromosomal_disorder: "#85e89d",
  imprinting_disorder: "#f0883e",
};

const state = {
  source: null,
  neighbors: [],
  selectedId: null,
};

const search = document.getElementById("search");
const suggestions = document.getElementById("suggestions");
const goBtn = document.getElementById("go");
const loading = document.getElementById("loading");
const panel = document.getElementById("panel");
const useLitToggle = document.getElementById("use-literature");
const explainToggle = document.getElementById("explain");

let chosen = null;

const debounce = (fn, ms) => {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
};

async function fetchSuggestions(q) {
  if (!q || q.length < 1) {
    suggestions.classList.add("hidden");
    return;
  }
  const r = await fetch(`/api/diseases/search?q=${encodeURIComponent(q)}`);
  if (!r.ok) return;
  const items = await r.json();
  if (!items.length) {
    suggestions.classList.add("hidden");
    return;
  }
  suggestions.innerHTML = items
    .map(
      (d) => `
    <li data-id="${d.id}" data-name="${d.name}">
      ${d.name}
      ${d.synonyms && d.synonyms.length ? `<span class="syn">— ${d.synonyms.slice(0, 2).join(", ")}</span>` : ""}
    </li>
  `,
    )
    .join("");
  suggestions.classList.remove("hidden");
}

search.addEventListener(
  "input",
  debounce((e) => fetchSuggestions(e.target.value.trim()), 150),
);

search.addEventListener("focus", () => {
  if (search.value.trim()) fetchSuggestions(search.value.trim());
});

document.addEventListener("click", (e) => {
  if (!suggestions.contains(e.target) && e.target !== search) {
    suggestions.classList.add("hidden");
  }
});

suggestions.addEventListener("click", (e) => {
  const li = e.target.closest("li");
  if (!li) return;
  chosen = { id: li.dataset.id, name: li.dataset.name };
  search.value = li.dataset.name;
  suggestions.classList.add("hidden");
  runQuery();
});

search.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    goBtn.click();
  }
});

const weightInputs = document.querySelectorAll(".weight-grid input[type=range]");
weightInputs.forEach((inp) => {
  inp.addEventListener("input", () => {
    document.querySelector(`[data-out="${inp.dataset.dim}"]`).textContent = parseFloat(inp.value).toFixed(2);
  });
});

function getWeights() {
  const w = {};
  weightInputs.forEach((inp) => {
    w[inp.dataset.dim] = parseFloat(inp.value);
  });
  return w;
}

goBtn.addEventListener("click", async () => {
  const q = search.value.trim();
  if (!q) return;
  if (!chosen || chosen.name !== q) {
    // resolve via search
    const r = await fetch(`/api/diseases/search?q=${encodeURIComponent(q)}&limit=1`);
    const items = await r.json();
    if (!items.length) {
      panel.innerHTML = `<div class="panel-empty">No match for "${q}". Try a different spelling.</div>`;
      return;
    }
    chosen = items[0];
    search.value = chosen.name;
  }
  await runQuery();
});

async function runQuery() {
  loading.classList.remove("hidden");
  panel.innerHTML = `<div class="panel-empty">Computing similarity…</div>`;
  goBtn.disabled = true;
  try {
    const body = {
      weights: getWeights(),
      top_k: 8,
      use_literature: useLitToggle.checked,
      explain: explainToggle.checked,
    };
    const r = await fetch(`/api/diseases/${encodeURIComponent(chosen.id)}/neighbors`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!r.ok) {
      panel.innerHTML = `<div class="panel-empty">Error: ${r.status}</div>`;
      return;
    }
    const data = await r.json();
    state.source = data.source;
    state.neighbors = data.neighbors;
    state.selectedId = null;
    renderGraph();
    renderSourcePanel(data.source);
  } finally {
    loading.classList.add("hidden");
    goBtn.disabled = false;
  }
}

function renderSourcePanel(source) {
  panel.innerHTML = `
    <h2>${source.name}</h2>
    <div class="id">${source.id} · ${source.category || ""}</div>
    <div class="explanation">
      Showing 8 nearest cousin diseases. Click any node in the graph to see why it scored close.
      ${source.top_authors && source.top_authors.length ? `<span class="provider">top authors: ${source.top_authors.slice(0, 3).join(", ")}</span>` : ""}
    </div>
  `;
}

function renderNeighborPanel(n) {
  const dimsHtml = Object.entries(n.dimensions)
    .map(([name, dim]) => {
      const pct = Math.round(dim.score * 100);
      return `
      <div class="dim">
        <span class="name">${name}</span>
        <div class="bar"><div style="width:${pct}%"></div></div>
        <span class="score">${dim.score.toFixed(2)}</span>
        <span class="detail">${dim.detail || ""}</span>
      </div>`;
    })
    .join("");
  const authorsHtml =
    n.shared_authors && n.shared_authors.length
      ? `<div class="authors"><strong>Shared authors:</strong> ${n.shared_authors.slice(0, 6).join(", ")}</div>`
      : "";
  const expl = n.explanation;
  const explHtml = expl
    ? `<div class="explanation">${expl.text}<span class="provider">${expl.provider} · ${expl.model}${expl.warning ? " · " + expl.warning : ""}</span></div>`
    : "";
  panel.innerHTML = `
    <h2>${n.name}</h2>
    <div class="id">${n.id} · ${n.category || ""}</div>
    <div class="composite">composite ${n.composite.toFixed(3)}</div>
    ${explHtml}
    <div class="dims">${dimsHtml}</div>
    ${authorsHtml}
  `;
}

function renderGraph() {
  const svg = d3.select("#graph svg");
  svg.selectAll("*").remove();
  const container = document.getElementById("graph");
  const width = container.clientWidth;
  const height = container.clientHeight;

  if (!state.source) return;

  const nodes = [
    { id: state.source.id, name: state.source.name, category: state.source.category, isSource: true },
    ...state.neighbors.map((n) => ({
      id: n.id,
      name: n.name,
      category: n.category,
      composite: n.composite,
      isSource: false,
    })),
  ];
  const links = state.neighbors.map((n) => ({
    source: state.source.id,
    target: n.id,
    weight: n.composite,
  }));

  const sim = d3
    .forceSimulation(nodes)
    .force(
      "link",
      d3
        .forceLink(links)
        .id((d) => d.id)
        .distance((d) => 60 + (1 - d.weight) * 220)
        .strength((d) => 0.2 + d.weight * 0.7),
    )
    .force("charge", d3.forceManyBody().strength(-260))
    .force("center", d3.forceCenter(width / 2, height / 2))
    .force("collide", d3.forceCollide(38));

  const link = svg
    .append("g")
    .selectAll("line")
    .data(links)
    .join("line")
    .attr("class", "link")
    .attr("stroke-width", (d) => 1 + d.weight * 5);

  const node = svg
    .append("g")
    .selectAll("g")
    .data(nodes)
    .join("g")
    .attr("class", (d) => "node" + (d.isSource ? " source" : ""))
    .call(
      d3
        .drag()
        .on("start", (event, d) => {
          if (!event.active) sim.alphaTarget(0.3).restart();
          d.fx = d.x;
          d.fy = d.y;
        })
        .on("drag", (event, d) => {
          d.fx = event.x;
          d.fy = event.y;
        })
        .on("end", (event, d) => {
          if (!event.active) sim.alphaTarget(0);
          d.fx = null;
          d.fy = null;
        }),
    )
    .on("click", (_, d) => {
      svg.selectAll(".node").classed("selected", false);
      d3.select(event.currentTarget).classed("selected", true);
      if (d.isSource) {
        renderSourcePanel(state.source);
      } else {
        const neighbor = state.neighbors.find((n) => n.id === d.id);
        if (neighbor) renderNeighborPanel(neighbor);
      }
    });

  node
    .append("circle")
    .attr("r", (d) => (d.isSource ? 22 : 10 + (d.composite || 0) * 20))
    .attr("fill", (d) => CATEGORY_COLORS[d.category] || "#8b949e");

  node
    .append("text")
    .attr("dy", (d) => (d.isSource ? 36 : 24))
    .text((d) => shortName(d.name));

  sim.on("tick", () => {
    link
      .attr("x1", (d) => d.source.x)
      .attr("y1", (d) => d.source.y)
      .attr("x2", (d) => d.target.x)
      .attr("y2", (d) => d.target.y);
    node.attr("transform", (d) => `translate(${d.x},${d.y})`);
  });
}

function shortName(name) {
  if (name.length <= 28) return name;
  return name.slice(0, 26) + "…";
}

window.addEventListener("resize", () => {
  if (state.source) renderGraph();
});
