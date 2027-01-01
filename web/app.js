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
let isDirty = false;

const $ = (id) => document.getElementById(id);

const savedUrl = localStorage.getItem("ds2_garlic_url");
if (savedUrl && $("garlicUrl")) $("garlicUrl").value = savedUrl;

function setDirty(flag) {
  isDirty = flag;
  const badge = $("dirtyBadge");
  if (badge) badge.classList.toggle("hidden", !flag);
}

function showToast(msg, isError = false) {
  const el = $("statusToast");
  if (!el) return;
  el.textContent = msg;
  el.className = isError ? "banner banner-warn" : "banner banner-ok";
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 9000);
}

/* === Modal de progreso en tiempo real === */
function renderProgressUI(pct, step, logItems, status = "running") {
  $("progressPct").textContent = `${pct}%`;
  $("progressStep").textContent = step;
  const fill = $("progressFill");
  fill.style.width = `${pct}%`;
  fill.classList.remove("is-done", "is-error");
  if (status === "done") fill.classList.add("is-done");
  if (status === "error") fill.classList.add("is-error");

  const ul = $("progressLog");
  ul.innerHTML = "";
  (logItems || []).forEach((line, idx, arr) => {
    const li = document.createElement("li");
    const isLast = idx === arr.length - 1;
    if (status === "error" && isLast) {
      li.className = "err";
      li.textContent = `✕ ${line}`;
    } else if (status === "done" || !isLast) {
      li.className = "done";
      li.textContent = `✓ ${line}`;
    } else {
      li.className = "current";
      li.textContent = `▸ ${line}`;
    }
    ul.appendChild(li);
  });
  ul.scrollTop = ul.scrollHeight;
}

async function runWithProgress(title, taskFn, keepOpenOnSuccess = false) {
  $("progressTitle").textContent = title;
  $("progressFooter").classList.add("hidden");
  $("progressModal").classList.remove("hidden");
  renderProgressUI(5, "Iniciando...", ["Iniciando..."], "running");

  let polling = true;
  const pollLoop = async () => {
    while (polling) {
      try {
        const r = await fetch("/api/progress", { cache: "no-store" });
        if (r.ok) {
          const p = await r.json();
          if (p.step) renderProgressUI(p.percent, p.step, p.log, "running");
        }
      } catch (_) {}
      await new Promise((res) => setTimeout(res, 120));
    }
  };

  const pollPromise = pollLoop();
  try {
    const result = await taskFn();
    polling = false;
    await pollPromise;

    // Leer estado final exacto del servidor
    try {
      const r = await fetch("/api/progress", { cache: "no-store" });
      if (r.ok) {
        const p = await r.json();
        renderProgressUI(100, p.step || "Operación completada.", p.log, "done");
      }
    } catch (_) {
      renderProgressUI(100, "Operación completada.", ["Operación completada."], "done");
    }

    if (keepOpenOnSuccess) {
      $("progressFooter").classList.remove("hidden");
    } else {
      setTimeout(() => $("progressModal").classList.add("hidden"), 550);
    }
    return result;
  } catch (err) {
    polling = false;
    await pollPromise;
    renderProgressUI(100, err.message || "Error inesperado.", [err.message || "Error"], "error");
    $("progressFooter").classList.remove("hidden");
    throw err;
  }
}

$("progressCloseBtn").addEventListener("click", () => {
  $("progressModal").classList.add("hidden");
});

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
      sam_cryptobiotes: parseInt($("samCryptobiotes")?.value || "0", 10),

    },
  };
}

async function uploadFile(file) {
  if (!file) return;
  try {
    const data = await runWithProgress("CARGANDO ARCHIVO LOCAL", async () => {
      const buf = await file.arrayBuffer();
      const res = await fetch("/api/load", {
        method: "POST",
        headers: { "X-Filename": encodeURIComponent(file.name) },
        body: buf,
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.error || "Error al leer el archivo.");
      return json;
    });
    state = data;
    setDirty(false);
    renderAll();
    showToast(`Guardado local cargado: ${data.filename} (${data.facilities.length} instalaciones).`);
  } catch (_) {}
}

async function connectGarlic() {
  const url = $("garlicUrl").value.trim();
  localStorage.setItem("ds2_garlic_url", url);
  $("garlicConnectBtn").disabled = true;
  try {
    const data = await runWithProgress("CONECTANDO CON PS5 // GARLICSAVEMGR", async () => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 15000);
      try {
        const res = await fetch("/api/garlic/saves", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url }),
          signal: controller.signal,
        });
        const json = await res.json();
        if (!res.ok) throw new Error(json.error || "No se pudo conectar con GarlicSaveMgr.");
        if (!json.saves?.length) {
          throw new Error("Conectado a la PS5, pero no se encontraron guardados de Death Stranding 2 (PPSA02015).");
        }
        return json;
      } catch (e) {
        if (e.name === "AbortError") {
          throw new Error("Tiempo de espera agotado (15s). Revisa la IP de la PS5 y la consola de DS2_SaveEditor.bat.");
        }
        throw e;
      } finally {
        clearTimeout(timer);
      }
    });

    garlicSlots = [...data.saves].sort((a, b) => {
      const aBu = a.save_name.startsWith("sdimg_sce_bu_") ? 1 : 0;
      const bBu = b.save_name.startsWith("sdimg_sce_bu_") ? 1 : 0;
      return aBu - bBu;
    });
    const sel = $("garlicSlotSelect");
    sel.innerHTML = "";
    const tags = { manual: "[MANUAL ★]", autosave: "[AUTO]", checkpoint: "[CHK]", other: "[OTRO]" };
    for (const s of garlicSlots) {
      const opt = document.createElement("option");
      opt.value = String(s.idx);
      const isBackup = s.save_name.startsWith("sdimg_sce_bu_");
      const prefix = isBackup ? "[BACKUP PS5]" : (tags[s.save_kind] || "");
      opt.textContent = `${prefix} ${s.save_name}`;
      sel.appendChild(opt);
    }

    sel.classList.remove("hidden");
    $("garlicLoadBtn").classList.remove("hidden");
    $("garlicHint").textContent = `PS5 conectada (${data.url}) · ${garlicSlots.length} guardados de Death Stranding 2 detectados.`;
  } catch (err) {
    console.error("connectGarlic error:", err);
  } finally {
    $("garlicConnectBtn").disabled = false;
  }
}


async function loadFromGarlic() {
  const url = $("garlicUrl").value.trim();
  const idx = parseInt($("garlicSlotSelect").value, 10);
  const slot = garlicSlots.find((s) => s.idx === idx);
  $("garlicLoadBtn").disabled = true;
  try {
    const data = await runWithProgress(`DESCARGANDO ${slot?.save_name || "SAVE"} DESDE PS5`, async () => {
      const res = await fetch("/api/garlic/load", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, idx, save_name: slot ? slot.save_name : `slot_${idx}` }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.error || "Error cargando desde PS5.");
      return json;
    });
    state = data;
    setDirty(false);
    renderAll();
    showToast(`✓ Descargado desde PS5 (${slot?.save_name}) y desmontado correctamente.`);
  } catch (_) {
  } finally {
    $("garlicLoadBtn").disabled = false;
  }
}

async function pushToGarlic() {
  if (!state?.garlic) return;
  const ok = confirm(
    `Se enviará el checkpoint.dat modificado a ${state.garlic.save_name} en tu PS5 y se desmontará automáticamente.\n\n¿Confirmas que Death Stranding 2 está CERRADO en la consola?`
  );
  if (!ok) return;

  $("pushPs5Btn").disabled = true;
  try {
    const data = await runWithProgress(
      `ENVIANDO ${state.garlic.save_name} A PS5`,
      async () => {
        const res = await fetch("/api/garlic/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(buildPatchPayload()),
        });
        const json = await res.json();
        if (!res.ok) throw new Error(json.error || "Error subiendo a la PS5.");
        return json;
      },
      true // Dejar el modal abierto al finalizar para confirmar visualmente el desmontaje
    );
    setDirty(false);
    $("metaMd5").textContent = data.md5;
    showToast(
      `✓ ${data.save_name} actualizado y desmontado en PS5 | Backup local: ${data.backup} | MD5: ${data.md5}`
    );
  } catch (_) {
  } finally {
    $("pushPs5Btn").disabled = false;
  }
}

async function exportSave() {
  $("exportBtn").disabled = true;
  try {
    const result = await runWithProgress("GENERANDO CHECKPOINT.DAT", async () => {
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
      return { md5, repacked, blob };
    });

    const url = URL.createObjectURL(result.blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "checkpoint.dat";
    a.click();
    URL.revokeObjectURL(url);
    setDirty(false);
    showToast(`✓ Exportado checkpoint.dat | Bloques recomprimidos: [${result.repacked}] | MD5: ${result.md5}`);
  } catch (_) {
  } finally {
    $("exportBtn").disabled = false;
  }
}

function renderAll() {
  $("dropZone").classList.add("hidden");
  $("workspace").classList.remove("hidden");
  $("exportBtn").disabled = false;
  $("pushPs5Btn").classList.toggle("hidden", !state.garlic);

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
  if ($("samCryptobiotes")) $("samCryptobiotes").value = p.sam_cryptobiotes ?? 0;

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
  setDirty(true);
  renderFacilities();
  showToast(`Se aplicó ${val} a ${count} instalaciones. Pulsa "ENVIAR A PS5" o "DESCARGAR .DAT".`);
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
  setDirty(true);
});

["samChiral", "samCryptobiotes", "likesNpc", "likesPorters", "likesGiven", "clockDay", "clockHour", "playtimeHours"].forEach((id) => {
  const el = $(id);
  if (el) el.addEventListener("input", () => setDirty(true));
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

/* === Watchdog de pestaña / navegador === */
const makeTabId = () =>
  typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;

let TAB_ID = makeTabId();

function postLifecycle(url, payload, useBeacon = false) {
  const body = JSON.stringify(payload);
  if (useBeacon && navigator.sendBeacon) {
    const blob = new Blob([body], { type: "text/plain;charset=UTF-8" });
    if (navigator.sendBeacon(url, blob)) return;
  }
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    keepalive: true,
    cache: "no-store",
  }).catch(() => {});
}

function sendHeartbeat(useBeacon = false) {
  postLifecycle(
    "/api/heartbeat",
    { tab_id: TAB_ID, visible: document.visibilityState === "visible" },
    useBeacon
  );
}

sendHeartbeat();
setInterval(() => sendHeartbeat(false), 5000);

document.addEventListener("visibilitychange", () => {
  sendHeartbeat(document.visibilityState === "hidden");
});

window.addEventListener("pageshow", (e) => {
  if (e.persisted) TAB_ID = makeTabId();
  sendHeartbeat(false);
});


window.addEventListener("beforeunload", (e) => {
  if (isDirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});

window.addEventListener("pagehide", () => {
  postLifecycle("/api/bye", { tab_id: TAB_ID }, true);
});


