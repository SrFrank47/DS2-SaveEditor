const MAT_KEYS = [
  "chiral_crystals",
  "resins",
  "metals",
  "ceramics",
  "chemicals",
  "special_alloys",
];

let state = null;
let garlicSlots = [];

const $ = (id) => document.getElementById(id);

// Recordar última IP de GarlicSaveMgr
const savedUrl = localStorage.getItem("ds2_garlic_url");
if (savedUrl && $("garlicUrl")) $("garlicUrl").value = savedUrl;

function showToast(msg, isError = false) {
  const el = $("statusToast");
  if (!el) return alert(msg);
  el.textContent = msg;
  el.className = isError ? "banner banner-warn" : "banner banner-ok";
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 8000);
}

function buildPatchPayload() {
  return {
    facilities: state.facilities.map((f) => ({
      id: f.id,
      connection_level: f.connection_level,
      materials: f.materials,
    })),
    player: {
      sam_chiral_crystals: parseInt($("samChiral")?.value || "0", 10),
      likes_npc: parseInt($("likesNpc").value || "0", 10),
      likes_porters: parseInt($("likesPorters").value || "0", 10),
      likes_given: parseInt($("likesGiven").value || "0", 10),
      clock_day: parseInt($("clockDay").value || "0", 10),
      clock_hour: parseFloat($("clockHour").value || "0"),
      playtime_hours: parseFloat($("playtimeHours").value || "0"),
    },
  };
}

async function uploadFile(file) {
  if (!file) return;
  try {
    const buf = await file.arrayBuffer();
    const res = await fetch("/api/load", {
      method: "POST",
      headers: { "X-Filename": encodeURIComponent(file.name) },
      body: buf,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Error al leer el archivo.");
    state = data;
    renderAll();
    showToast(`Guardado local cargado: ${data.filename} (${data.facilities.length} instalaciones).`);
  } catch (err) {
    alert("Error: " + err.message);
  }
}

async function connectGarlic() {
  const url = $("garlicUrl").value.trim();
  localStorage.setItem("ds2_garlic_url", url);
  const btn = $("garlicConnectBtn");
  btn.disabled = true;
  btn.textContent = "CONECTANDO...";
  try {
    const res = await fetch("/api/garlic/saves", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo conectar con GarlicSaveMgr.");
    garlicSlots = data.saves || [];
    const sel = $("garlicSlotSelect");
    sel.innerHTML = "";
    if (!garlicSlots.length) {
      throw new Error("Conectado a la PS5, pero no se encontraron guardados de Death Stranding 2 (PPSA02015).");
    }
    const tags = { manual: "[MANUAL ★]", autosave: "[AUTO]", checkpoint: "[CHK]", other: "[OTRO]" };
    for (const s of garlicSlots) {
      const opt = document.createElement("option");
      opt.value = String(s.idx);
      opt.textContent = `${tags[s.save_kind] || ""} ${s.save_name}`;
      sel.appendChild(opt);
    }
    sel.classList.remove("hidden");
    $("garlicLoadBtn").classList.remove("hidden");
    $("garlicHint").textContent = `PS5 conectada (${data.url}) · ${garlicSlots.length} guardados de Death Stranding 2 detectados.`;
  } catch (err) {
    alert("Error GarlicSaveMgr: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "CONECTAR PS5";
  }
}

async function loadFromGarlic() {
  const url = $("garlicUrl").value.trim();
  const idx = parseInt($("garlicSlotSelect").value, 10);
  const slot = garlicSlots.find((s) => s.idx === idx);
  const btn = $("garlicLoadBtn");
  btn.disabled = true;
  btn.textContent = "DESCARGANDO...";
  try {
    const res = await fetch("/api/garlic/load", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, idx, save_name: slot ? slot.save_name : `slot_${idx}` }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Error cargando desde PS5.");
    state = data;
    renderAll();
    showToast(`Descargado desde PS5 (${slot?.save_name}) y desmontado correctamente.`);
  } catch (err) {
    alert("Error: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "CARGAR DESDE PS5";
  }
}

async function pushToGarlic() {
  if (!state?.garlic) return;
  const ok = confirm(
    `Se enviará el checkpoint.dat modificado a ${state.garlic.save_name} en tu PS5 y se desmontará automáticamente.\n\n¿Confirmas que Death Stranding 2 está CERRADO en la consola?`
  );
  if (!ok) return;

  const btn = $("pushPs5Btn");
  btn.disabled = true;
  btn.textContent = "ENVIANDO A PS5...";
  try {
    const res = await fetch("/api/garlic/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildPatchPayload()),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Error subiendo a la PS5.");
    $("metaMd5").textContent = data.md5;
    showToast(
      `✓ ${data.save_name} actualizado y desmontado en PS5 | Backup local: ${data.backup} | MD5: ${data.md5}`
    );
  } catch (err) {
    showToast("Error PS5: " + err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "ENVIAR A PS5 (AUTO-DESMONTAR)";
  }
}

function renderAll() {
  $("dropZone").classList.add("hidden");
  $("workspace").classList.remove("hidden");
  $("exportBtn").disabled = false;

  const pushBtn = $("pushPs5Btn");
  if (state.garlic) {
    pushBtn.classList.remove("hidden");
  } else {
    pushBtn.classList.add("hidden");
  }

  $("metaTitle").textContent = state.title || "(Sin título)";
  $("metaDesc").textContent = state.description || "";
  const kindLabels = {
    manual: "Guardado manual (Recomendado)",
    autosave: "Autoguardado",
    checkpoint: "Punto de control",
    unknown: "Desconocido",
  };
  $("metaKind").textContent = kindLabels[state.save_kind] || state.save_kind;
  $("metaBuild").textContent = state.build;
  $("metaMd5Status").textContent = state.md5_valid ? "Válido" : "No coincide";
  $("metaMd5Status").style.color = state.md5_valid ? "var(--ok)" : "var(--danger)";
  $("metaMd5").textContent = state.md5;

  const warn = $("warnBanner");
  if (state.save_kind !== "manual") {
    warn.textContent = "Aviso: estás editando un autoguardado o punto de control. Para evitar sobrescrituras del juego, se recomienda usar un Guardado manual.";
    warn.classList.remove("hidden");
  } else {
    warn.classList.add("hidden");
  }

  renderFacilities();
  renderPlayer();
  renderSections();
}

function renderFacilities() {
  const q = $("facSearch").value.trim().toLowerCase();
  const onlyDisc = $("onlyDiscovered").checked;
  const tbody = $("facTbody");
  tbody.innerHTML = "";

  for (const fac of state.facilities) {
    if (onlyDisc && !fac.discovered) continue;
    if (q && !String(fac.id).includes(q) && !fac.name.toLowerCase().includes(q)) continue;

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="mono">${fac.id}</td>
      <td>${fac.name}</td>
      <td><input type="number" class="lvl-input" min="0" max="5" value="${fac.connection_level}" data-fid="${fac.id}" data-field="lvl" /></td>
      ${MAT_KEYS.map(
        (k) => `<td><input type="number" min="0" max="999999" value="${fac.materials[k]}" data-fid="${fac.id}" data-mat="${k}" /></td>`
      ).join("")}
    `;
    tbody.appendChild(tr);
  }
}

function renderPlayer() {
  const p = state.player;
  if ($("samChiral")) $("samChiral").value = p.sam_chiral_crystals ?? 0;
  $("likesNpc").value = p.likes_npc;
  $("likesPorters").value = p.likes_porters;
  $("likesGiven").value = p.likes_given;
  $("clockDay").value = p.clock_day;
  $("clockHour").value = p.clock_hour;
  $("playtimeHours").value = p.playtime_hours;
}

function renderSections() {
  const tbody = $("secTbody");
  tbody.innerHTML = state.sections
    .map(
      (s) => `
      <tr>
        <td class="mono">${s.id}</td>
        <td class="mono">${s.offset}</td>
        <td>${s.size.toLocaleString()}</td>
        <td class="mono">${s.version}</td>
      </tr>`
    )
    .join("");
}

function applyBulk(onlyDiscovered) {
  const val = Math.max(0, Math.min(999999, parseInt($("bulkVal").value || "0", 10)));
  let count = 0;
  for (const fac of state.facilities) {
    if (onlyDiscovered && !fac.discovered) continue;
    for (const k of MAT_KEYS) fac.materials[k] = val;
    count++;
  }
  renderFacilities();
  showToast(`Se aplicó ${val} a ${count} instalaciones. Pulsa "ENVIAR A PS5" o "DESCARGAR .DAT".`);
}

async function exportSave() {
  try {
    $("exportBtn").disabled = true;
    const res = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildPatchPayload()),
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.error || "Error al exportar.");
    }
    const md5 = res.headers.get("X-DS2-MD5") || "";
    const repacked = res.headers.get("X-DS2-Repacked") || "";
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "checkpoint.dat";
    a.click();
    URL.revokeObjectURL(url);
    showToast(`Exportado checkpoint.dat | Bloques recomprimidos: [${repacked}] | MD5: ${md5}`);
  } catch (err) {
    showToast("Error: " + err.message, true);
  } finally {
    $("exportBtn").disabled = false;
  }
}

// Eventos
$("fileInput").addEventListener("change", (e) => uploadFile(e.target.files[0]));
$("exportBtn").addEventListener("click", exportSave);
$("garlicConnectBtn").addEventListener("click", connectGarlic);
$("garlicLoadBtn").addEventListener("click", loadFromGarlic);
$("pushPs5Btn").addEventListener("click", pushToGarlic);
$("facSearch").addEventListener("input", renderFacilities);
$("onlyDiscovered").addEventListener("change", renderFacilities);
$("bulkDiscBtn").addEventListener("click", () => applyBulk(true));
$("bulkAllBtn").addEventListener("click", () => applyBulk(false));

$("facTbody").addEventListener("input", (e) => {
  const inp = e.target;
  const fid = parseInt(inp.dataset.fid, 10);
  const fac = state.facilities.find((f) => f.id === fid);
  if (!fac) return;
  if (inp.dataset.field === "lvl") {
    fac.connection_level = Math.max(0, Math.min(5, parseInt(inp.value || "0", 10)));
  } else if (inp.dataset.mat) {
    fac.materials[inp.dataset.mat] = Math.max(0, Math.min(999999, parseInt(inp.value || "0", 10)));
  }
});

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $("tab-" + btn.dataset.tab).classList.add("active");
  });
});

const dz = $("dropZone");
["dragenter", "dragover"].forEach((ev) =>
  document.addEventListener(ev, (e) => {
    e.preventDefault();
    dz.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((ev) =>
  document.addEventListener(ev, (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
  })
);
document.addEventListener("drop", (e) => {
  const f = e.dataTransfer?.files?.[0];
  if (f) uploadFile(f);
});
