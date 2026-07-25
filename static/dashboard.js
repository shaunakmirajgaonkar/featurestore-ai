const API = "";
let latencyChart, recordsChart;
let currentFgId = null;

function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleString() : "—"; }

function initTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });
}

async function fetchJSON(url, opts) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `request failed (${res.status})`);
  return data;
}

// ---------------------------------------------------------------- overview
async function loadOverview() {
  const data = await fetchJSON(`${API}/api/dashboard/overview`);
  const t = data.totals;

  document.getElementById("metric-grid").innerHTML = [
    { label: "feature groups", value: t.feature_groups, sub: `${t.offline_records} offline records` },
    { label: "online entities", value: t.online_entities, sub: "latest values served" },
    { label: "validation rejection rate", value: `${(t.rejection_rate * 100).toFixed(1)}%`, sub: `${t.rejected}/${t.validations} rejected` },
    { label: "avg serving latency", value: t.avg_serving_latency_ms !== null ? `${t.avg_serving_latency_ms} ms` : "—", sub: "online point lookups" },
  ].map(c => `<div class="metric-card"><div class="label">${c.label}</div><div class="value">${c.value}</div><div class="sub">${c.sub}</div></div>`).join("");

  const serving = [...data.recent_serving].reverse();
  const ctx1 = document.getElementById("latencyChart");
  if (latencyChart) latencyChart.destroy();
  latencyChart = new Chart(ctx1, {
    type: "line",
    data: {
      labels: serving.map((r, i) => i + 1),
      datasets: [{ data: serving.map(r => r.latency_ms), borderColor: "#2f6fe0", backgroundColor: "rgba(47,111,224,0.08)", fill: true, tension: 0.3, pointRadius: 2, borderWidth: 2 }],
    },
    options: {
      responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { display: false }, grid: { display: false } },
        y: { ticks: { color: "#8a8f98", callback: v => `${v} ms` }, grid: { color: "rgba(15,17,21,0.05)" }, beginAtZero: true },
      },
    },
  });

  const ctx2 = document.getElementById("recordsChart");
  if (recordsChart) recordsChart.destroy();
  recordsChart = new Chart(ctx2, {
    type: "bar",
    data: {
      labels: data.per_group.map(g => g.name),
      datasets: [
        { label: "offline", data: data.per_group.map(g => g.offline_count), backgroundColor: "#2f6fe0", borderRadius: 4 },
        { label: "online", data: data.per_group.map(g => g.online_count), backgroundColor: "#8ab0f0", borderRadius: 4 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, plugins: { legend: { display: true, labels: { color: "#5b6068", boxWidth: 10, font: { size: 11 } } } },
      scales: {
        x: { ticks: { color: "#8a8f98" }, grid: { display: false } },
        y: { ticks: { color: "#8a8f98" }, grid: { color: "rgba(15,17,21,0.05)" }, beginAtZero: true },
      },
    },
  });

  document.querySelector("#groups-summary-table tbody").innerHTML = data.per_group.map(g => `
    <tr>
      <td>${g.name}</td>
      <td>${g.offline_count}</td>
      <td>${g.online_count}</td>
      <td>${g.rejected_count > 0 ? `<span class="badge warn">${g.rejected_count}</span>` : "0"}</td>
    </tr>`).join("") || `<tr><td colspan="4" class="muted-note">No feature groups yet.</td></tr>`;
}

// ---------------------------------------------------------------- feature groups tab
async function loadFeatureGroups() {
  const groups = await fetchJSON(`${API}/api/feature-groups`);
  document.getElementById("fg-list").innerHTML = groups.map(g => `
    <div class="fg-card" onclick="selectFgFromList('${g.id}')">
      <div>
        <div class="name">${g.name}</div>
        <div class="meta">entity: ${g.entity_key} · ${g.version_count} version${g.version_count !== 1 ? "s" : ""} · ${g.offline_record_count} offline records · ${g.online_entity_count} online entities</div>
      </div>
      <i class="ti ti-chevron-right" aria-hidden="true"></i>
    </div>`).join("") || `<div class="muted-note">No feature groups yet — create one above.</div>`;

  const opts = groups.map(g => `<option value="${g.id}" data-name="${g.name}">${g.name}</option>`).join("");
  document.getElementById("fg-selector").innerHTML = `<option value="">— select a feature group —</option>` + opts;

  const nameOpts = groups.map(g => `<option value="${g.name}">${g.name}</option>`).join("");
  document.getElementById("online-fg-selector").innerHTML = `<option value="">— select a feature group —</option>` + nameOpts;
  document.getElementById("offline-fg-selector").innerHTML = `<option value="">— select a feature group —</option>` + nameOpts;

  const idOpts = groups.map(g => `<option value="${g.id}">${g.name}</option>`).join("");
  document.getElementById("quality-fg-selector").innerHTML = `<option value="">— select a feature group —</option>` + idOpts;
}

function selectFgFromList(fgId) {
  document.querySelector('.tab[data-tab="detail"]').click();
  document.getElementById("fg-selector").value = fgId;
  loadFgDetail(fgId);
}
window.selectFgFromList = selectFgFromList;

async function createFeatureGroup() {
  const name = document.getElementById("new-fg-name").value.trim();
  const entity_key = document.getElementById("new-fg-entity").value.trim();
  const description = document.getElementById("new-fg-desc").value.trim();
  const schemaRaw = document.getElementById("new-fg-schema").value.trim();
  const commit_message = document.getElementById("new-fg-commit").value.trim() || "Initial schema";

  if (!name || !entity_key || !schemaRaw) { alert("Name, entity key, and schema are required."); return; }
  let schema;
  try { schema = JSON.parse(schemaRaw); } catch { alert("Schema must be valid JSON."); return; }

  try {
    await fetchJSON(`${API}/api/feature-groups`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, entity_key, description, schema, commit_message }),
    });
    document.getElementById("new-fg-name").value = "";
    document.getElementById("new-fg-entity").value = "";
    document.getElementById("new-fg-desc").value = "";
    document.getElementById("new-fg-schema").value = "";
    loadFeatureGroups();
    loadOverview();
  } catch (e) {
    alert(`Error: ${e.message}`);
  }
}

// ---------------------------------------------------------------- detail tab
async function loadFgDetail(fgId) {
  if (!fgId) { document.getElementById("detail-content").style.display = "none"; return; }
  currentFgId = fgId;
  document.getElementById("detail-content").style.display = "block";

  const versions = await fetchJSON(`${API}/api/feature-groups/${fgId}/versions`);
  const validationLog = await fetchJSON(`${API}/api/feature-groups/${fgId}/validation-log`);

  document.getElementById("version-list").innerHTML = [...versions].reverse().map(v => `
    <div class="version-item">
      <div class="version-head">
        <span class="version-tag">v${v.version_num}</span>
        <span class="muted-note">${fmtTime(v.created_at)}</span>
      </div>
      <div class="version-msg">${v.commit_message}</div>
      <div class="version-schema">${JSON.stringify(JSON.parse(v.schema_json), null, 2)}</div>
    </div>`).join("") || `<div class="muted-note">No versions yet.</div>`;

  document.querySelector("#validation-table tbody").innerHTML = validationLog.map(v => `
    <tr>
      <td>${fmtTime(v.ts)}</td>
      <td>${v.entity_id}</td>
      <td>${v.status === "ok" ? '<span class="badge ok">ok</span>' : '<span class="badge error">rejected</span>'}</td>
      <td>${v.errors.length ? v.errors.join("; ") : "—"}</td>
    </tr>`).join("") || `<tr><td colspan="4" class="muted-note">No ingests yet.</td></tr>`;
}

async function createVersion() {
  if (!currentFgId) return;
  const schemaRaw = document.getElementById("version-schema").value.trim();
  const commit_message = document.getElementById("version-commit").value.trim();
  if (!schemaRaw || !commit_message) { alert("Schema and commit message are required."); return; }
  let schema;
  try { schema = JSON.parse(schemaRaw); } catch { alert("Schema must be valid JSON."); return; }

  try {
    await fetchJSON(`${API}/api/feature-groups/${currentFgId}/versions`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ schema, commit_message }),
    });
    document.getElementById("version-schema").value = "";
    document.getElementById("version-commit").value = "";
    loadFgDetail(currentFgId);
    loadFeatureGroups();
  } catch (e) {
    alert(`Error: ${e.message}`);
  }
}

async function ingestRecord() {
  if (!currentFgId) return;
  const entity_id = document.getElementById("ingest-entity-id").value.trim();
  const valuesRaw = document.getElementById("ingest-values").value.trim();
  const resultDiv = document.getElementById("ingest-result");
  if (!entity_id || !valuesRaw) { alert("Entity ID and values are required."); return; }
  let values;
  try { values = JSON.parse(valuesRaw); } catch { alert("Values must be valid JSON."); return; }

  try {
    const result = await fetchJSON(`${API}/api/feature-groups/${currentFgId}/ingest`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entity_id, values }),
    });
    if (result.status === "ok") {
      resultDiv.innerHTML = `<div class="result-block"><span class="badge ok">accepted</span></div>`;
    } else {
      resultDiv.innerHTML = `<div class="result-block"><span class="badge error">rejected</span><br>${result.errors.join("<br>")}</div>`;
    }
    loadFgDetail(currentFgId);
    loadFeatureGroups();
    loadOverview();
  } catch (e) {
    resultDiv.innerHTML = `<div class="result-block"><span class="badge error">Error: ${e.message}</span></div>`;
  }
}

// ---------------------------------------------------------------- serving tab
async function onlineLookup() {
  const fg = document.getElementById("online-fg-selector").value;
  const idsRaw = document.getElementById("online-entity-ids").value.trim();
  const resultDiv = document.getElementById("online-result");
  if (!fg || !idsRaw) { alert("Select a feature group and enter entity IDs."); return; }
  const entity_ids = idsRaw.split(",").map(s => s.trim()).filter(Boolean);

  try {
    const result = await fetchJSON(`${API}/api/serving/online`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ feature_group: fg, entity_ids }),
    });
    resultDiv.innerHTML = `<div class="result-block">` + Object.entries(result).map(([id, r]) => `
      <div class="entity-result">
        <span class="entity-id">${id}</span> ${r.found ? '<span class="badge ok">found</span>' : '<span class="badge warn">not found</span>'}
        ${r.found ? `<div class="values">${JSON.stringify(r.values)}</div><div class="muted-note">as of ${fmtTime(r.event_ts)}</div>` : ""}
      </div>`).join("") + `</div>`;
    loadOverview();
  } catch (e) {
    resultDiv.innerHTML = `<div class="result-block"><span class="badge error">Error: ${e.message}</span></div>`;
  }
}

async function offlineLookup() {
  const fg = document.getElementById("offline-fg-selector").value;
  const idsRaw = document.getElementById("offline-entity-ids").value.trim();
  const asOfRaw = document.getElementById("offline-as-of").value.trim();
  const resultDiv = document.getElementById("offline-result");
  if (!fg || !idsRaw) { alert("Select a feature group and enter entity IDs."); return; }
  const entity_ids = idsRaw.split(",").map(s => s.trim()).filter(Boolean);
  let as_of_ts = null;
  if (asOfRaw) {
    const d = new Date(asOfRaw);
    if (isNaN(d.getTime())) { alert("As-of date must be in YYYY-MM-DD format."); return; }
    as_of_ts = d.getTime() / 1000;
  }

  try {
    const result = await fetchJSON(`${API}/api/serving/offline`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ feature_group: fg, entity_ids, as_of_ts }),
    });
    resultDiv.innerHTML = `<div class="muted-note">as of ${fmtTime(result.as_of_ts)}</div><div class="result-block">` +
      Object.entries(result.features).map(([id, r]) => `
      <div class="entity-result">
        <span class="entity-id">${id}</span> ${r.found ? '<span class="badge ok">found</span>' : '<span class="badge warn">no record before this date</span>'}
        ${r.found ? `<div class="values">${JSON.stringify(r.values)}</div><div class="muted-note">event time: ${fmtTime(r.event_ts)}</div>` : ""}
      </div>`).join("") + `</div>`;
  } catch (e) {
    resultDiv.innerHTML = `<div class="result-block"><span class="badge error">Error: ${e.message}</span></div>`;
  }
}

// ---------------------------------------------------------------- quality tab
async function loadQuality(fgId) {
  if (!fgId) { document.getElementById("quality-content").style.display = "none"; return; }
  document.getElementById("quality-content").style.display = "block";

  const data = await fetchJSON(`${API}/api/feature-groups/${fgId}/quality`);

  document.getElementById("quality-metric-grid").innerHTML = [
    { label: "validation rejection rate", value: `${(data.validation.rejection_rate * 100).toFixed(1)}%`, sub: `${data.validation.rejected}/${data.validation.total}` },
    { label: "online freshness", value: data.freshness_seconds !== null ? `${Math.round(data.freshness_seconds)}s ago` : "—", sub: "most recent online write" },
  ].map(c => `<div class="metric-card"><div class="label">${c.label}</div><div class="value">${c.value}</div><div class="sub">${c.sub}</div></div>`).join("");

  document.querySelector("#skew-table tbody").innerHTML = Object.entries(data.per_feature).map(([name, f]) => {
    let skewClass = "skew-low", skewLabel = f.skew_pct !== null ? `${f.skew_pct}%` : "—";
    if (f.skew_pct !== null) {
      if (f.skew_pct > 25) skewClass = "skew-high";
      else if (f.skew_pct > 10) skewClass = "skew-med";
    }
    return `
      <tr>
        <td>${name}</td>
        <td>${f.offline_mean !== null ? f.offline_mean : "—"} <span class="muted-note">(n=${f.offline_count})</span></td>
        <td>${f.online_mean !== null ? f.online_mean : "—"} <span class="muted-note">(n=${f.online_count})</span></td>
        <td class="${skewClass}">${skewLabel}</td>
      </tr>`;
  }).join("") || `<tr><td colspan="4" class="muted-note">No numeric features to compare, or no data yet.</td></tr>`;
}

// ---------------------------------------------------------------- health + wiring
async function checkHealth() {
  const pill = document.getElementById("live-status");
  try {
    await fetchJSON(`${API}/`);
    pill.className = "status-pill up";
    pill.innerHTML = `<i class="ti ti-circle-filled"></i> platform live`;
  } catch {
    pill.className = "status-pill down";
    pill.innerHTML = `<i class="ti ti-circle-filled"></i> backend unreachable`;
  }
}

async function refreshAll() {
  await checkHealth();
  await loadOverview();
  await loadFeatureGroups();
  if (currentFgId) await loadFgDetail(currentFgId);
}

document.getElementById("refresh-btn").addEventListener("click", refreshAll);
document.getElementById("create-fg-btn").addEventListener("click", createFeatureGroup);
document.getElementById("fg-selector").addEventListener("change", (e) => loadFgDetail(e.target.value));
document.getElementById("create-version-btn").addEventListener("click", createVersion);
document.getElementById("ingest-btn").addEventListener("click", ingestRecord);
document.getElementById("online-lookup-btn").addEventListener("click", onlineLookup);
document.getElementById("offline-lookup-btn").addEventListener("click", offlineLookup);
document.getElementById("quality-fg-selector").addEventListener("change", (e) => loadQuality(e.target.value));

initTabs();
refreshAll();
setInterval(loadOverview, 8000);
