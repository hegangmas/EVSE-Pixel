const $ = (id) => document.getElementById(id);

const state = {
  connected: "disconnected", // disconnected | online | mock
  port: null,
  tool: "brush",
  color: [224, 138, 60],
  painting: false,
  paintButton: 0,
  frame: new Uint8Array(192),
  mode: 0,
  progress: 50,
  brightness: 50,
  frameTimer: null,
  frameDirty: false,
  otaBusy: false,
};

const cells = [];

function hexToRgb(hex) {
  const clean = hex.replace("#", "");
  return [
    parseInt(clean.slice(0, 2), 16),
    parseInt(clean.slice(2, 4), 16),
    parseInt(clean.slice(4, 6), 16),
  ];
}

function bytesToHex(arr) {
  let out = "";
  for (let i = 0; i < arr.length; i++) {
    out += arr[i].toString(16).padStart(2, "0");
  }
  return out;
}

function setMessage(text, isError = false) {
  const el = $("status-message");
  el.textContent = text;
  el.classList.toggle("is-error", isError);
}

async function api(path, body = null) {
  const opts = body
    ? {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    : { method: "GET" };
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}

function renderCell(idx) {
  const r = state.frame[idx * 3];
  const g = state.frame[idx * 3 + 1];
  const b = state.frame[idx * 3 + 2];
  const el = cells[idx];
  const lit = r > 0 || g > 0 || b > 0;
  if (!lit) {
    el.style.background = "#36322d";
    el.style.boxShadow = "none";
    return;
  }
  el.style.background = `rgb(${r}, ${g}, ${b})`;
  const diffused = $("chk-diffuser").checked;
  const spread = diffused ? 14 : 7;
  el.style.boxShadow = `0 0 ${spread}px rgba(${r}, ${g}, ${b}, 0.72)`;
}

function renderAllCells() {
  for (let i = 0; i < 64; i++) renderCell(i);
}

function scheduleFramePush() {
  if (!$("chk-sync").checked || state.connected === "disconnected" || state.otaBusy) return;
  state.frameDirty = true;
  if (state.frameTimer) return;
  state.frameTimer = setTimeout(async () => {
    state.frameTimer = null;
    if (!state.frameDirty) return;
    state.frameDirty = false;
    try {
      await api("/api/frame", { hex: bytesToHex(state.frame), keep_alive: true });
      updateModeHighlight(5);
    } catch (err) {
      setMessage(`推流失败：${err.message}`, true);
    }
  }, 16);
}

function paintIndex(idx, erase = false) {
  const [r, g, b] = erase ? [0, 0, 0] : state.color;
  const base = idx * 3;
  if (
    state.frame[base] === r &&
    state.frame[base + 1] === g &&
    state.frame[base + 2] === b
  ) {
    return;
  }
  state.frame[base] = r;
  state.frame[base + 1] = g;
  state.frame[base + 2] = b;
  renderCell(idx);
  scheduleFramePush();
}

function initGrid() {
  const grid = $("led-grid");
  for (let i = 0; i < 64; i++) {
    const cell = document.createElement("div");
    cell.className = "led-cell";
    cell.dataset.idx = String(i);
    cell.title = `D${i + 1} (${i % 8}, ${Math.floor(i / 8)})`;
    cell.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      state.painting = true;
      state.paintButton = e.button;
      const erase = e.button === 2 || state.tool === "erase";
      paintIndex(i, erase);
    });
    cell.addEventListener("pointerenter", () => {
      if (!state.painting) return;
      const erase = state.paintButton === 2 || state.tool === "erase";
      paintIndex(i, erase);
    });
    cell.addEventListener("contextmenu", (e) => e.preventDefault());
    grid.appendChild(cell);
    cells.push(cell);
  }
  window.addEventListener("pointerup", () => {
    state.painting = false;
  });
}

function clearDiagOverlay() {
  cells.forEach((c) => c.classList.remove("diag-open", "diag-short"));
  $("diag-legend").classList.add("hidden");
}

function applyDiagOverlay(scan) {
  clearDiagOverlay();
  if (!scan) return;
  const mark = (list, cls) => {
    for (const item of list || []) {
      const m = /^D(\d+)\./.exec(item);
      if (m) {
        const idx = Number(m[1]) - 1;
        if (idx >= 0 && idx < 64) cells[idx].classList.add(cls);
      }
    }
  };
  mark(scan.open, "diag-open");
  mark(scan.short, "diag-short");
  if ((scan.open && scan.open.length) || (scan.short && scan.short.length)) {
    $("diag-legend").classList.remove("hidden");
  }
}

function updateModeHighlight(mode) {
  state.mode = mode;
  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.mode) === mode);
  });
  const names = {
    0: "关闭",
    1: "插枪 / 默认",
    2: "等待",
    3: "充电",
    4: "结束",
    5: "实时推流",
  };
  $("mode-pill").textContent = names[mode] || "空闲";
}

function updateTelemetry(t) {
  if (!t) return;
  $("m-fps").textContent = state.connected === "disconnected" ? "—" : t.fps.toFixed(1);
  $("m-submitted").textContent = state.connected === "disconnected" ? "—" : String(t.submitted);
  $("m-dropped").textContent = state.connected === "disconnected" ? "—" : String(t.dropped);
  $("m-errors").textContent = state.connected === "disconnected" ? "—" : String(t.errors);
  if (state.connected === "disconnected") {
    $("m-uptime").textContent = "—";
  } else {
    const sec = Math.floor(t.ms / 1000);
    const min = Math.floor(sec / 60);
    $("m-uptime").textContent = min > 0 ? `${min}m ${sec % 60}s` : `${sec}s`;
  }
}

function syncCalibrateUI(cal) {
  if (!cal) return;
  $("slider-gamma").value = String(cal.gamma10);
  $("val-gamma").textContent = (cal.gamma10 / 10).toFixed(1);
  const [r, g, b] = cal.gain || [100, 100, 100];
  $("slider-gain-r").value = String(r);
  $("val-gain-r").textContent = `${r}%`;
  $("slider-gain-g").value = String(g);
  $("val-gain-g").textContent = `${g}%`;
  $("slider-gain-b").value = String(b);
  $("val-gain-b").textContent = `${b}%`;
  $("chk-deghost").checked = Boolean(cal.deghost);
}

function applySnapshot(snap) {
  state.connected = snap.state;
  state.port = snap.port;
  state.otaBusy = Boolean(snap.ota_busy);
  $("chk-reconnect").checked = Boolean(snap.auto_reconnect);

  const badge = $("conn-badge");
  const btn = $("btn-connect");
  badge.className = "badge";
  if (snap.state === "online") {
    badge.classList.add("badge-online");
    badge.textContent = "实板在线";
    $("m-source").textContent = "实板 USB";
    btn.textContent = "断开";
    btn.classList.remove("btn-primary");
  } else if (snap.state === "mock") {
    badge.classList.add("badge-mock");
    badge.textContent = "离线模拟";
    $("m-source").textContent = "Mock 模拟";
    btn.textContent = "断开";
    btn.classList.remove("btn-primary");
  } else {
    badge.classList.add("badge-offline");
    badge.textContent = snap.error ? "已失联" : "未连接";
    $("m-source").textContent = "未连接";
    btn.textContent = "连接";
    btn.classList.add("btn-primary");
  }

  $("slider-brightness").value = String(snap.brightness);
  $("val-brightness").textContent = `${snap.brightness}%`;
  $("slider-progress").value = String(snap.progress);
  $("val-progress").textContent = `${snap.progress}%`;
  updateModeHighlight(snap.streaming ? 5 : snap.mode);
  syncCalibrateUI(snap.calibration);
  updateTelemetry(snap.telemetry);

  if (snap.error) {
    setMessage(`连接异常：${snap.error}`, true);
  }
}

async function refreshPorts() {
  const { ports } = await api("/api/ports");
  const sel = $("port-select");
  const prev = sel.value;
  sel.innerHTML = "";
  for (const item of ports) {
    const opt = document.createElement("option");
    opt.value = item.port;
    opt.textContent = item.label;
    sel.appendChild(opt);
  }
  if (prev && ports.some((p) => p.port === prev)) {
    sel.value = prev;
  }
}

async function refreshPresets() {
  const cfg = await api("/api/presets");
  const box = $("preset-list");
  box.innerHTML = "";
  const profiles = cfg.profiles || {};
  for (const [name, gain] of Object.entries(profiles)) {
    const btn = document.createElement("button");
    btn.className = "preset-btn";
    btn.innerHTML = `<span>${name}</span><small>${gain.join("/")}</small>`;
    btn.addEventListener("click", async () => {
      const gamma10 = Number($("slider-gamma").value);
      const deghost = $("chk-deghost").checked ? 1 : 0;
      syncCalibrateUI({ gamma10, gain, deghost });
      if (state.connected === "disconnected") {
        setMessage(`已加载预设 ${name}（连接设备后下发）。`);
        return;
      }
      try {
        await api("/api/calibrate", { gamma10, gain, deghost });
        setMessage(`已应用白平衡预设 ${name} (${gain.join("/")})。`);
      } catch (err) {
        setMessage(`应用预设失败：${err.message}`, true);
      }
    });
    box.appendChild(btn);
  }
}

async function refreshFirmwares() {
  const { items } = await api("/api/firmware");
  const list = $("fw-list");
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = `<div class="hint" style="margin:0">未在 build/arm/ 发现可用的 OTA .bin 固件。</div>`;
    return;
  }
  for (const fw of items) {
    const row = document.createElement("div");
    row.className = "fw-item";
    row.innerHTML = `
      <div class="fw-meta">
        <strong>${fw.name}</strong>
        <small>${fw.size} B · CRC32 ${fw.crc32}</small>
      </div>
      <button class="btn btn-sm btn-primary">一键刷写</button>
    `;
    row.querySelector("button").addEventListener("click", () => startLocalOta(fw.name));
    list.appendChild(row);
  }
}

async function startLocalOta(name) {
  if (state.connected === "disconnected") {
    setMessage("请先连接设备再执行 OTA。", true);
    return;
  }
  state.otaBusy = true;
  $("ota-progress-wrap").classList.remove("hidden");
  setOtaProgress(0, `正在准备刷写 ${name}...`);
  try {
    const res = await api("/api/ota", { name });
    setMessage(`OTA 完成：${name} (${res.crc32})`);
  } catch (err) {
    setMessage(`OTA 失败：${err.message}`, true);
  } finally {
    state.otaBusy = false;
  }
}

function setOtaProgress(pct, text) {
  $("ota-progress-wrap").classList.remove("hidden");
  $("ota-progress-pct").textContent = `${pct}%`;
  $("ota-progress-bar").style.width = `${Math.max(0, Math.min(100, pct))}%`;
  $("ota-progress-text").textContent = text;
}

function applyPattern(name) {
  const f = state.frame;
  f.fill(0);
  const setPx = (x, y, r, g, b) => {
    const idx = (y * 8 + x) * 3;
    f[idx] = r;
    f[idx + 1] = g;
    f[idx + 2] = b;
  };
  for (let y = 0; y < 8; y++) {
    for (let x = 0; x < 8; x++) {
      if (name === "red") setPx(x, y, 255, 45, 35);
      else if (name === "green") setPx(x, y, 40, 230, 110);
      else if (name === "blue") setPx(x, y, 45, 130, 255);
      else if (name === "warmwhite") setPx(x, y, 255, 224, 175);
      else if (name === "checker") {
        if ((x + y) % 2 === 0) setPx(x, y, 240, 165, 70);
      } else if (name === "gradient") {
        setPx(x, y, Math.round(255 - x * 18), Math.round(90 + y * 22), Math.round(35 + x * 24));
      } else if (name === "border") {
        if (x === 0 || x === 7 || y === 0 || y === 7) setPx(x, y, 235, 150, 60);
      }
    }
  }
  if (name === "heart") {
    const rows = [
      "01100110",
      "11111111",
      "11111111",
      "11111111",
      "01111110",
      "00111100",
      "00011000",
      "00000000",
    ];
    for (let y = 0; y < 8; y++) {
      for (let x = 0; x < 8; x++) {
        if (rows[y][x] === "1") setPx(x, y, 245, 72, 66);
      }
    }
  }
  renderAllCells();
  scheduleFramePush();
}

function setColor(hex) {
  state.color = hexToRgb(hex);
  $("color-picker").value = hex.toLowerCase();
  $("color-hex").textContent = hex.toUpperCase();
  state.tool = "brush";
  $("tool-brush").classList.add("active");
  $("tool-erase").classList.remove("active");
}

function bindEvents() {
  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`panel-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "ota") refreshFirmwares().catch(() => {});
    });
  });

  $("btn-refresh").addEventListener("click", async () => {
    try {
      await refreshPorts();
      setMessage("设备列表已刷新。");
    } catch (err) {
      setMessage(err.message, true);
    }
  });

  $("btn-connect").addEventListener("click", async () => {
    try {
      if (state.connected !== "disconnected") {
        const snap = await api("/api/disconnect", {});
        applySnapshot(snap);
        setMessage("已断开连接并释放串口锁。");
      } else {
        const port = $("port-select").value;
        const snap = await api("/api/connect", {
          port,
          auto_reconnect: $("chk-reconnect").checked,
        });
        applySnapshot(snap);
        setMessage(`已连接到 ${port}。`);
      }
    } catch (err) {
      setMessage(`操作失败：${err.message}`, true);
    }
  });

  $("chk-reconnect").addEventListener("change", async (e) => {
    try {
      await api("/api/auto_reconnect", { enabled: e.target.checked });
    } catch (err) {
      setMessage(err.message, true);
    }
  });

  $("btn-off").addEventListener("click", async () => {
    try {
      const snap = await api("/api/off", {});
      applySnapshot(snap);
      setMessage("已发送熄灯指令。");
    } catch (err) {
      setMessage(`熄灯失败：${err.message}`, true);
    }
  });

  $("chk-diffuser").addEventListener("change", (e) => {
    $("led-grid").classList.toggle("diffuser", e.target.checked);
    renderAllCells();
  });

  $("btn-clear-diag").addEventListener("click", clearDiagOverlay);

  $("color-picker").addEventListener("input", (e) => setColor(e.target.value));
  document.querySelectorAll(".swatch").forEach((sw) => {
    sw.addEventListener("click", () => setColor(sw.dataset.color));
  });

  $("tool-brush").addEventListener("click", () => {
    state.tool = "brush";
    $("tool-brush").classList.add("active");
    $("tool-erase").classList.remove("active");
  });

  $("tool-erase").addEventListener("click", () => {
    state.tool = "erase";
    $("tool-erase").classList.add("active");
    $("tool-brush").classList.remove("active");
  });

  $("btn-fill").addEventListener("click", () => {
    const [r, g, b] = state.color;
    for (let i = 0; i < 64; i++) {
      state.frame[i * 3] = r;
      state.frame[i * 3 + 1] = g;
      state.frame[i * 3 + 2] = b;
    }
    renderAllCells();
    scheduleFramePush();
  });

  $("btn-clear").addEventListener("click", () => {
    state.frame.fill(0);
    renderAllCells();
    scheduleFramePush();
  });

  document.querySelectorAll(".mode-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const mode = Number(btn.dataset.mode);
      const progress = Number($("slider-progress").value);
      try {
        const snap = await api("/api/state", { mode, progress });
        applySnapshot(snap);
        setMessage(`已切换到模式 ${mode}（进度 ${progress}%）。`);
      } catch (err) {
        setMessage(`切换模式失败：${err.message}`, true);
      }
    });
  });

  document.querySelectorAll("#rotation-grid button").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const rotation = Number(btn.dataset.rotation);
      try {
        const snap = await api("/api/rotation", { rotation });
        applySnapshot(snap);
        setMessage(`显示方向已旋转到 ${rotation * 90}°。`);
      } catch (err) {
        setMessage(`旋转失败（旧固件不支持 0x16）：${err.message}`, true);
      }
    });
  });

  let brightTimer = null;
  $("slider-brightness").addEventListener("input", (e) => {
    const val = Number(e.target.value);
    $("val-brightness").textContent = `${val}%`;
    clearTimeout(brightTimer);
    brightTimer = setTimeout(async () => {
      if (state.connected === "disconnected") return;
      try {
        await api("/api/brightness", { percent: val });
      } catch (err) {
        setMessage(`调亮度失败：${err.message}`, true);
      }
    }, 35);
  });

  let progTimer = null;
  $("slider-progress").addEventListener("input", (e) => {
    const val = Number(e.target.value);
    $("val-progress").textContent = `${val}%`;
    clearTimeout(progTimer);
    progTimer = setTimeout(async () => {
      if (state.connected === "disconnected" || state.mode > 4) return;
      try {
        await api("/api/state", { mode: state.mode, progress: val });
      } catch (err) {
        setMessage(`更新进度失败：${err.message}`, true);
      }
    }, 50);
  });

  document.querySelectorAll("#pattern-grid button").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyPattern(btn.dataset.pattern);
      setMessage(`已加载图案：${btn.textContent}。`);
    });
  });

  // Calibration tab
  let calTimer = null;
  const pushCalibration = () => {
    const gamma10 = Number($("slider-gamma").value);
    const gain = [
      Number($("slider-gain-r").value),
      Number($("slider-gain-g").value),
      Number($("slider-gain-b").value),
    ];
    const deghost = $("chk-deghost").checked ? 1 : 0;
    $("val-gamma").textContent = (gamma10 / 10).toFixed(1);
    $("val-gain-r").textContent = `${gain[0]}%`;
    $("val-gain-g").textContent = `${gain[1]}%`;
    $("val-gain-b").textContent = `${gain[2]}%`;
    if (state.connected === "disconnected") return;
    clearTimeout(calTimer);
    calTimer = setTimeout(async () => {
      try {
        await api("/api/calibrate", { gamma10, gain, deghost });
      } catch (err) {
        setMessage(`校准失败：${err.message}`, true);
      }
    }, 45);
  };
  ["slider-gamma", "slider-gain-r", "slider-gain-g", "slider-gain-b", "chk-deghost"].forEach((id) => {
    $(id).addEventListener("input", pushCalibration);
    $(id).addEventListener("change", pushCalibration);
  });

  $("btn-save-preset").addEventListener("click", async () => {
    const name = $("input-preset-name").value.trim();
    if (!name) {
      setMessage("请先输入预设名称。", true);
      return;
    }
    const gain = [
      Number($("slider-gain-r").value),
      Number($("slider-gain-g").value),
      Number($("slider-gain-b").value),
    ];
    try {
      await api("/api/presets/save", { name, gain });
      $("input-preset-name").value = "";
      await refreshPresets();
      setMessage(`已保存白平衡预设：${name} (${gain.join("/")})。`);
    } catch (err) {
      setMessage(`保存预设失败：${err.message}`, true);
    }
  });

  // Diagnostics tab
  $("btn-scan").addEventListener("click", async () => {
    if (state.connected === "disconnected") {
      setMessage("请先连接设备再执行开短路扫描。", true);
      return;
    }
    $("btn-scan").disabled = true;
    $("diag-state").textContent = "扫描中...";
    try {
      const res = await api("/api/scan", {});
      $("diag-state").textContent = res.state === "done" ? "正常完成" : res.state;
      $("diag-open-cnt").textContent = String((res.open || []).length);
      $("diag-short-cnt").textContent = String((res.short || []).length);
      applyDiagOverlay(res);
      if (!res.open.length && !res.short.length) {
        $("diag-details").textContent = "全部 64 颗 LED（192 路通道）均无开路或短路异常。";
      } else {
        $("diag-details").textContent =
          `开路 (${res.open.length}): ${res.open.join(", ") || "无"}\n` +
          `短路 (${res.short.length}): ${res.short.join(", ") || "无"}`;
      }
      setMessage(`开短路扫描完成：开路 ${res.open.length}，短路 ${res.short.length}。`);
    } catch (err) {
      $("diag-state").textContent = "失败";
      setMessage(`扫描失败：${err.message}`, true);
    } finally {
      $("btn-scan").disabled = false;
    }
  });

  // OTA tab
  $("btn-refresh-fw").addEventListener("click", () => refreshFirmwares());
  $("btn-upload-ota").addEventListener("click", async () => {
    const input = $("input-fw-file");
    if (!input.files || !input.files.length) {
      setMessage("请先选择一个 .bin 固件文件。", true);
      return;
    }
    if (state.connected === "disconnected") {
      setMessage("请先连接设备再执行 OTA。", true);
      return;
    }
    const file = input.files[0];
    const buf = new Uint8Array(await file.arrayBuffer());
    let binStr = "";
    for (let i = 0; i < buf.length; i++) binStr += String.fromCharCode(buf[i]);
    const b64 = btoa(binStr);
    state.otaBusy = true;
    setOtaProgress(0, `正在刷写 ${file.name}...`);
    try {
      const res = await api("/api/ota", { b64, label: file.name });
      setMessage(`上传固件 OTA 完成：${file.name} (${res.crc32})`);
    } catch (err) {
      setMessage(`上传固件 OTA 失败：${err.message}`, true);
    } finally {
      state.otaBusy = false;
    }
  });
}


// ---- Charging-session replay ----
const replay = {
  sessions: [],
  detail: null,
  active: false,
  playing: false,
  scrubbing: false,
  position_s: 0,
  duration_s: 0,
};

const REPLAY_STATE_NAMES = {
  unplugged: "未插枪",
  plugged: "已插枪",
  waiting: "等待（谷电）",
  charging: "充电中",
  complete: "已充满",
  fault: "故障",
};
const REPLAY_EVENT_NAMES = {
  plug_in: "插枪",
  wait_start: "开始等待",
  charge_start: "开始充电",
  taper_start: "进入涓流",
  charge_complete: "充电完成",
  fault: "故障",
};

function fmtClock(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
    : `${m}:${String(s).padStart(2, "0")}`;
}

function drawReplayCurves() {
  const canvas = $("replay-curves");
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  const detail = replay.detail;
  if (!detail || !detail.samples.length) return;
  const duration = detail.duration_s || 1;
  const maxPower = Math.max(1, detail.charger_kw || 7);
  const pad = 8;
  const plot = (get, max, colour) => {
    ctx.beginPath();
    detail.samples.forEach((sample, i) => {
      const x = pad + (sample.t_s / duration) * (W - 2 * pad);
      const y = H - pad - (get(sample) / max) * (H - 2 * pad);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = colour;
    ctx.lineWidth = 2.5;
    ctx.stroke();
  };
  plot((sample) => sample.soc, 100, "#2f9e63");
  plot((sample) => sample.power_kw, maxPower, "#d98a2b");
  // Event ticks
  ctx.fillStyle = "#b87333";
  for (const ev of detail.events || []) {
    const x = pad + (ev.t_s / duration) * (W - 2 * pad);
    ctx.fillRect(x - 1, H - pad - 8, 2, 8);
  }
  // Playhead
  const px = pad + (replay.position_s / duration) * (W - 2 * pad);
  ctx.strokeStyle = "#2c2925";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(px, pad);
  ctx.lineTo(px, H - pad);
  ctx.stroke();
}

function renderReplayEvents() {
  const box = $("replay-events");
  box.innerHTML = "";
  const detail = replay.detail;
  if (!detail || !detail.duration_s) return;
  for (const ev of detail.events || []) {
    const btn = document.createElement("button");
    btn.className = "replay-event" + (ev.type === "fault" ? " is-fault" : "");
    btn.style.left = `${(ev.t_s / detail.duration_s) * 100}%`;
    btn.title = `${REPLAY_EVENT_NAMES[ev.type] || ev.type} · ${fmtClock(ev.t_s)}`;
    btn.addEventListener("click", async () => {
      try {
        applyReplaySnapshot(await api("/api/replay/seek", { position_s: ev.t_s }));
      } catch (err) {
        setMessage(`跳转失败：${err.message}`, true);
      }
    });
    box.appendChild(btn);
  }
}

async function loadReplayDetail(sessionId) {
  replay.detail = await api(`/api/replay/session?id=${encodeURIComponent(sessionId)}`);
  replay.duration_s = replay.detail.duration_s;
  renderReplayEvents();
  drawReplayCurves();
}

async function refreshReplaySessions() {
  const { sessions } = await api("/api/replay/sessions");
  replay.sessions = sessions;
  const sel = $("replay-session-select");
  sel.innerHTML = "";
  for (const item of sessions) {
    const opt = document.createElement("option");
    opt.value = item.id;
    opt.textContent = `${item.name}（${fmtClock(item.duration_s)}）`;
    sel.appendChild(opt);
  }
  if (sessions.length) await loadReplayDetail(sel.value);
  const snap = await api("/api/replay/status");
  applyReplaySnapshot(snap);
}

function applyReplaySnapshot(snap) {
  if (!snap) return;
  replay.active = Boolean(snap.active);
  replay.playing = Boolean(snap.playing);
  replay.position_s = snap.position_s || 0;
  if (snap.duration_s) replay.duration_s = snap.duration_s;
  $("btn-replay-play").textContent = replay.playing ? "暂停" : "播放";
  $("chk-replay-loop").checked = Boolean(snap.loop);
  const stateName = snap.state ? (REPLAY_STATE_NAMES[snap.state] || snap.state) : "未开始";
  $("replay-state-pill").textContent = snap.active
    ? `${stateName}${snap.fault_code ? " · " + snap.fault_code : ""}`
    : "未开始";
  $("replay-r-state").textContent = snap.active ? stateName : "—";
  $("replay-r-soc").textContent = snap.soc == null ? "—" : `${snap.soc.toFixed(1)}%`;
  $("replay-r-power").textContent = snap.power_kw == null ? "—" : `${snap.power_kw.toFixed(2)} kW`;
  $("replay-r-energy").textContent = snap.energy_kwh == null ? "—" : `${snap.energy_kwh.toFixed(2)} kWh`;
  $("replay-clock").textContent = `${fmtClock(replay.position_s)} / ${fmtClock(replay.duration_s)}`;
  if (!replay.scrubbing && replay.duration_s > 0) {
    $("replay-timeline").value = String(Math.round((replay.position_s / replay.duration_s) * 1000));
  }
  if (snap.session_id && $("replay-session-select").value !== snap.session_id) {
    $("replay-session-select").value = snap.session_id;
    loadReplayDetail(snap.session_id).catch(() => {});
  }
  if (replay.active && snap.frame_hex) {
    for (let i = 0; i < 192; i++) {
      state.frame[i] = parseInt(snap.frame_hex.slice(i * 2, i * 2 + 2), 16);
    }
    renderAllCells();
    updateModeHighlight(5);
  }
  drawReplayCurves();
}

function bindReplayEvents() {
  $("replay-session-select").addEventListener("change", async (e) => {
    try {
      await loadReplayDetail(e.target.value);
      replay.position_s = 0;
      drawReplayCurves();
    } catch (err) {
      setMessage(`加载会话失败：${err.message}`, true);
    }
  });

  $("btn-replay-play").addEventListener("click", async () => {
    try {
      if (replay.playing) {
        applyReplaySnapshot(await api("/api/replay/pause", {}));
        setMessage("回放已暂停（板子保持当前帧）。");
      } else if (replay.active) {
        applyReplaySnapshot(await api("/api/replay/resume", {}));
        setMessage("回放继续。");
      } else {
        const speedVal = $("replay-speed-select").value;
        const snap = await api("/api/replay/start", {
          session_id: $("replay-session-select").value,
          speed: speedVal === "default" ? null : Number(speedVal),
          loop: $("chk-replay-loop").checked,
        });
        applyReplaySnapshot(snap);
        setMessage(`开始回放：${snap.name}，约 ${Math.round(snap.duration_s / snap.speed)} 秒播完。`);
      }
    } catch (err) {
      setMessage(`回放操作失败：${err.message}`, true);
    }
  });

  $("btn-replay-stop").addEventListener("click", async () => {
    try {
      applyReplaySnapshot(await api("/api/replay/stop", {}));
      replay.active = false;
      state.frame.fill(0);
      renderAllCells();
      setMessage("回放已停止。");
    } catch (err) {
      setMessage(`停止失败：${err.message}`, true);
    }
  });

  $("replay-speed-select").addEventListener("change", async (e) => {
    if (!replay.active) return;
    try {
      const val = e.target.value;
      applyReplaySnapshot(await api("/api/replay/speed", {
        speed: val === "default" ? null : Number(val),
      }));
    } catch (err) {
      setMessage(`变速失败：${err.message}`, true);
    }
  });

  $("chk-replay-loop").addEventListener("change", async (e) => {
    if (!replay.active) return;
    try {
      applyReplaySnapshot(await api("/api/replay/loop", { loop: e.target.checked }));
    } catch (err) {
      setMessage(err.message, true);
    }
  });

  let seekTimer = null;
  const timeline = $("replay-timeline");
  timeline.addEventListener("pointerdown", () => { replay.scrubbing = true; });
  window.addEventListener("pointerup", () => { replay.scrubbing = false; });
  timeline.addEventListener("input", (e) => {
    if (!replay.duration_s) return;
    const pos = (Number(e.target.value) / 1000) * replay.duration_s;
    replay.position_s = pos;
    $("replay-clock").textContent = `${fmtClock(pos)} / ${fmtClock(replay.duration_s)}`;
    drawReplayCurves();
    clearTimeout(seekTimer);
    seekTimer = setTimeout(async () => {
      try {
        if (!replay.active) {
          const speedVal = $("replay-speed-select").value;
          await api("/api/replay/start", {
            session_id: $("replay-session-select").value,
            speed: speedVal === "default" ? null : Number(speedVal),
            loop: $("chk-replay-loop").checked,
          });
          applyReplaySnapshot(await api("/api/replay/pause", {}));
        }
        applyReplaySnapshot(await api("/api/replay/seek", { position_s: pos }));
      } catch (err) {
        setMessage(`拖动定位失败：${err.message}`, true);
      }
    }, 60);
  });
}

function connectSSE() {
  const es = new EventSource("/api/events");
  es.addEventListener("connection", (ev) => {
    applySnapshot(JSON.parse(ev.data));
  });
  es.addEventListener("status", (ev) => {
    updateTelemetry(JSON.parse(ev.data));
  });
  es.addEventListener("replay", (ev) => {
    applyReplaySnapshot(JSON.parse(ev.data));
  });
  es.addEventListener("ota_progress", (ev) => {
    const d = JSON.parse(ev.data);
    setOtaProgress(d.percent || 0, d.message || d.stage);
    if (d.stage === "verified") {
      setMessage(d.message, false);
    } else if (d.stage === "error") {
      setMessage(d.message, true);
    }
  });
}

async function boot() {
  initGrid();
  bindEvents();
  bindReplayEvents();
  await Promise.all([refreshPorts(), refreshPresets(), refreshFirmwares(), refreshReplaySessions()]);
  const snap = await api("/api/status");
  applySnapshot(snap);
  connectSSE();
}

boot();
