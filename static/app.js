const messagesEl = document.getElementById("messages");
const chatScrollEl = document.getElementById("chat-scroll");
const emptyStateEl = document.getElementById("empty-state");
const typingRowEl = document.getElementById("typing-row");
const typingAvatarEl = document.getElementById("typing-avatar");
const typingLabelEl = document.getElementById("typing-label");

const avatarStackEl = document.getElementById("avatar-stack");
const roomTitleEl = document.getElementById("room-title");
const enginePillsEl = document.getElementById("engine-pills");
const welcomeAvatarsEl = document.getElementById("welcome-avatars");
const starterChipsEl = document.getElementById("starter-chips");
const mentionBarEl = document.getElementById("mention-bar");
const memTabsEl = document.getElementById("mem-tabs");
const rosterListEl = document.getElementById("roster-list");

const selectTurnsEl = document.getElementById("select-turns");
const inputTextEl = document.getElementById("input-text");
const btnSend = document.getElementById("btn-send");
const btnContinue = document.getElementById("btn-continue");
const btnStop = document.getElementById("btn-stop");
const btnClear = document.getElementById("btn-clear");
const btnToggleMem = document.getElementById("btn-toggle-mem");

const memoryPaneEl = document.getElementById("memory-pane");
const memEditorEl = document.getElementById("mem-editor");
const btnSaveMem = document.getElementById("btn-save-mem");
const btnCompress = document.getElementById("btn-compress");
const memStatsEl = document.getElementById("mem-stats");
const memToastEl = document.getElementById("mem-toast");

let roomConfig = null;
let agentMap = {};
let seenIds = new Set();
let activeMemScope = "";
let memSnapshots = {};
let latestStatus = null;
let toastTimer = null;
let gameUI = null;

function showMemToast(text) {
  memToastEl.textContent = text;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    memToastEl.textContent = "";
  }, 3000);
}

function scrollToBottom() {
  requestAnimationFrame(() => {
    chatScrollEl.scrollTop = chatScrollEl.scrollHeight;
  });
}

function updateMemStats() {
  const txt = memEditorEl.value;
  const lines = txt ? txt.split("\n").length : 0;
  const label = (agentMap[activeMemScope] && agentMap[activeMemScope].name) || activeMemScope;
  memStatsEl.textContent = `${label} · ${txt.length} 字 · ${lines} 行`;
  btnSaveMem.disabled = txt === (memSnapshots[activeMemScope] || "");
}

function applyMemoryMeta(meta, force = false) {
  if (!meta || !meta.scope) return;
  const sc = meta.scope;
  const wasDirty = memEditorEl.value !== (memSnapshots[activeMemScope] || "");
  memSnapshots[sc] = meta.content || "";
  if (sc === activeMemScope && (!wasDirty || force)) {
    memEditorEl.value = memSnapshots[sc];
  }
  updateMemStats();
}

function switchMemScope(scope) {
  if (!agentMap[scope]) return;
  activeMemScope = scope;
  memTabsEl.querySelectorAll(".mem-tab").forEach((t) => {
    t.classList.toggle("active", t.dataset.scope === activeMemScope);
  });
  memEditorEl.value = memSnapshots[activeMemScope] || "";
  updateMemStats();
}

function buildConfigUI(cfg) {
  roomConfig = cfg;
  agentMap = Object.fromEntries((cfg.agents || []).map((a) => [a.id, a]));
  document.title = cfg.roomTitle || "Silicon Living Room";
  roomTitleEl.textContent = cfg.roomTitle || "Silicon Living Room";

  // Topbar avatars
  avatarStackEl.innerHTML = cfg.agents
    .map((a) => `<img src="${a.avatar}" alt="${a.name}" class="mini-av" style="box-shadow:0 0 0 1.5px ${a.color}" />`)
    .join("");

  // Topbar clickable engine pills (click to toggle sleep protection)
  enginePillsEl.innerHTML = cfg.agents
    .map((a) => `<span id="pill-${a.id}" data-agent="${a.id}" class="engine-pill">${a.name} …</span>`)
    .join("");
  enginePillsEl.querySelectorAll(".engine-pill").forEach((el) => {
    el.addEventListener("click", async () => {
      const aid = el.dataset.agent;
      const curMuted = Boolean(latestStatus && latestStatus.agents && latestStatus.agents[aid] && latestStatus.agents[aid].muted);
      await fetch("/api/agent/mute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent: aid, muted: !curMuted }),
      });
    });
  });

  // Welcome avatars & starter chips
  welcomeAvatarsEl.innerHTML = cfg.agents
    .map((a, i) => `${i > 0 ? '<span class="spark">✨</span>' : ""}<img src="${a.avatar}" alt="${a.name}" />`)
    .join("");

  const names = cfg.agents.map((a) => a.name);
  const first = names[0] || "Nova";
  const second = names[1] || first;
  const starters = [
    { label: "👋 大家先互相打个招呼", text: "@全体 欢迎来到硅基小客厅！大家先互相打个招呼介绍一下自己吧～" },
    { label: "💼 聊聊最近都在忙啥", text: "今天各位都在帮人类解决什么好玩的问题呀？" },
    { label: `✨ ${first} × ${second} 互怼`, text: `@${first} @${second} 你们俩谁下五子棋更厉害呀？` },
  ];
  starterChipsEl.innerHTML = starters
    .map((s) => `<button class="starter-chip" data-text="${s.text.replace(/"/g, "&quot;")}">${s.label}</button>`)
    .join("");
  starterChipsEl.querySelectorAll(".starter-chip").forEach((btn) => {
    btn.addEventListener("click", () => void sendCurrentInput(btn.dataset.text || ""));
  });

  // Mention bar
  mentionBarEl.innerHTML =
    cfg.agents.map((a) => `<button class="mention-btn" data-insert="@${a.name} ">@${a.name}</button>`).join("") +
    `<button class="mention-btn" data-insert="@全体 ">@全体</button>`;
  mentionBarEl.querySelectorAll(".mention-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      inputTextEl.value = (btn.dataset.insert || "") + inputTextEl.value;
      inputTextEl.focus();
    });
  });

  // Memory tabs
  memTabsEl.innerHTML = cfg.agents
    .map((a, idx) => `<button class="mem-tab ${idx === 0 ? "active" : ""}" data-scope="${a.id}" role="tab">${a.name}</button>`)
    .join("");
  memTabsEl.querySelectorAll(".mem-tab").forEach((tab) => {
    tab.addEventListener("click", () => switchMemScope(tab.dataset.scope));
  });
  activeMemScope = cfg.agents[0] ? cfg.agents[0].id : "";

  // Roster list
  rosterListEl.innerHTML = cfg.agents
    .map(
      (a) => `
      <div class="roster-item" id="roster-${a.id}">
        <img src="${a.avatar}" alt="${a.name}" />
        <div>
          <div class="r-name">${a.name}</div>
          <div class="r-sub">${a.title} · ${a.provider}</div>
        </div>
        <span class="dot green" id="roster-dot-${a.id}"></span>
      </div>`
    )
    .join("");
}

function applyStatus(st) {
  if (!st) return;
  latestStatus = st;
  if (st.maxAutoTurns) selectTurnsEl.value = String(st.maxAutoTurns);

  const agentStatuses = st.agents || {};
  for (const [aid, info] of Object.entries(agentStatuses)) {
    const a = agentMap[aid];
    const el = document.getElementById(`pill-${aid}`);
    const dot = document.getElementById(`roster-dot-${aid}`);
    if (el && a) {
      if (info.muted) {
        el.textContent = `${a.name} 💤`;
        el.className = "engine-pill muted";
        el.title = `${a.name} 休眠保护中（${info.muteReason || "已暂停请求"}）· 点击唤醒`;
      } else {
        el.textContent = `${a.name} ${info.ready ? "🟢" : "🔴"}`;
        el.className = `engine-pill ${info.ready ? "ok" : "warn"}`;
        el.title = `${a.name}：${info.label}${info.detail ? ` (${info.detail})` : ""} · 点击切换休眠保护`;
      }
    }
    if (dot) {
      dot.className = `dot ${info.muted ? "muted" : info.ready ? "green" : "warn"}`;
    }
  }

  const running = st.roomStatus === "running";
  btnStop.classList.toggle("hidden", !running);
  btnContinue.disabled = running;

  if (st.typing && agentMap[st.typing]) {
    const a = agentMap[st.typing];
    typingAvatarEl.src = a.avatar;
    typingLabelEl.textContent = `${a.name} 正在输入`;
    typingRowEl.classList.remove("hidden");
    scrollToBottom();
  } else {
    typingRowEl.classList.add("hidden");
  }
}

function renderMessage(msg) {
  if (!msg || !msg.id || seenIds.has(msg.id)) return;
  seenIds.add(msg.id);

  if (msg.sender !== "system") emptyStateEl.classList.add("hidden");

  const row = document.createElement("div");
  row.className = `msg-row ${msg.sender}`;

  if (msg.sender === "system") {
    const pill = document.createElement("div");
    pill.className = "sys-pill";
    pill.textContent = msg.text;
    row.appendChild(pill);
    messagesEl.appendChild(row);
    scrollToBottom();
    return;
  }

  if (msg.sender === "user") {
    const av = document.createElement("div");
    av.className = "user-av";
    av.textContent = (roomConfig && roomConfig.user && roomConfig.user.badge) || "H";
    row.appendChild(av);
  } else {
    const a = agentMap[msg.sender];
    if (a) {
      row.style.setProperty("--agent-color", a.color);
      row.style.setProperty("--agent-accent", a.accent || a.color);
    }
    const av = document.createElement("img");
    av.className = "msg-avatar";
    av.src = (a && a.avatar) || "";
    av.alt = msg.senderName || msg.sender;
    row.appendChild(av);
  }

  const body = document.createElement("div");
  body.className = "msg-body";

  const meta = document.createElement("div");
  meta.className = "msg-meta";
  const nameSpan = document.createElement("span");
  nameSpan.className = "msg-name";
  nameSpan.textContent = msg.senderName || msg.sender;
  const timeSpan = document.createElement("span");
  timeSpan.textContent = msg.timeStr || "";
  meta.appendChild(nameSpan);
  meta.appendChild(timeSpan);

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.textContent = msg.text;

  body.appendChild(meta);
  body.appendChild(bubble);
  row.appendChild(body);
  messagesEl.appendChild(row);
  scrollToBottom();
}

async function sendCurrentInput(overrideText = null) {
  const text = (overrideText !== null ? overrideText : inputTextEl.value).trim();
  if (!text) return;
  if (overrideText === null) inputTextEl.value = "";
  btnSend.disabled = true;
  try {
    const res = await fetch("/api/messages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, turns: Number(selectTurnsEl.value) }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      alert(err.detail || "发送失败");
    }
  } finally {
    btnSend.disabled = false;
    inputTextEl.focus();
  }
}

btnSend.addEventListener("click", () => void sendCurrentInput());
inputTextEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    void sendCurrentInput();
  }
});

selectTurnsEl.addEventListener("change", async () => {
  await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ maxAutoTurns: Number(selectTurnsEl.value) }),
  });
});

btnContinue.addEventListener("click", async () => {
  await fetch("/api/continue", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ turns: 3 }),
  });
});

btnStop.addEventListener("click", async () => {
  await fetch("/api/stop", { method: "POST" });
});

btnClear.addEventListener("click", async () => {
  if (!confirm("确定清空当前聊天记录流吗？（右侧各成员隔离记忆本会完整保留）")) return;
  await fetch("/api/clear", { method: "POST" });
});

btnToggleMem.addEventListener("click", () => {
  memoryPaneEl.classList.toggle("collapsed");
});

memEditorEl.addEventListener("input", updateMemStats);

btnSaveMem.addEventListener("click", async () => {
  if (!activeMemScope) return;
  btnSaveMem.disabled = true;
  const res = await fetch("/api/memory", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scope: activeMemScope, content: memEditorEl.value }),
  });
  if (res.ok) {
    const data = await res.json();
    applyMemoryMeta(data.memory, true);
    showMemToast("已保存 ✓");
  } else {
    showMemToast("保存失败");
    btnSaveMem.disabled = false;
  }
});

btnCompress.addEventListener("click", async () => {
  if (!activeMemScope) return;
  btnCompress.disabled = true;
  const oldLabel = btnCompress.textContent;
  btnCompress.textContent = "✨ 提炼整理中…";
  try {
    const res = await fetch("/api/memory/compress", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scope: activeMemScope }),
    });
    if (res.ok) {
      const data = await res.json();
      applyMemoryMeta(data.memory, true);
      showMemToast("已提炼压缩 ✓");
    } else {
      const err = await res.json().catch(() => ({}));
      showMemToast(err.detail || "提炼失败");
    }
  } finally {
    btnCompress.textContent = oldLabel;
    btnCompress.disabled = false;
  }
});

const GAME_ROUTES = {
  config: ["POST", "/api/game/config"],
  gomoku_start: ["POST", "/api/game/gomoku/start"],
  gomoku_move: ["POST", "/api/game/gomoku/move"],
  gomoku_stop: ["POST", "/api/game/gomoku/stop"],
  ddz_start: ["POST", "/api/game/ddz/start"],
  ddz_bid: ["POST", "/api/game/ddz/bid"],
  ddz_play: ["POST", "/api/game/ddz/play"],
  ddz_pass: ["POST", "/api/game/ddz/pass"],
  ddz_hint: ["GET", "/api/game/ddz/hint"],
  ddz_stop: ["POST", "/api/game/ddz/stop"],
};

async function callGameHttp(action, payload = {}) {
  const route = GAME_ROUTES[action];
  if (!route) throw new Error(`Unknown game action: ${action}`);
  const [method, url] = route;
  const opts = { method };
  if (method !== "GET") {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(payload || {});
  }
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "操作失败");
  return data;
}

async function init() {
  const res = await fetch("/api/init");
  const data = await res.json();
  buildConfigUI(data.config);

  if (typeof window.initGameUI === "function") {
    gameUI = window.initGameUI({ callGame: callGameHttp, roomConfig: data.config });
  }

  applyStatus(data.status);
  if (data.game && gameUI) gameUI.applyGameState(data.game);
  if (data.memories) {
    Object.values(data.memories).forEach((m) => applyMemoryMeta(m, true));
  }
  (data.messages || []).forEach(renderMessage);

  const es = new EventSource("/api/events");
  es.addEventListener("message", (e) => renderMessage(JSON.parse(e.data)));
  es.addEventListener("status", (e) => applyStatus(JSON.parse(e.data)));
  es.addEventListener("game", (e) => { if (gameUI) gameUI.applyGameState(JSON.parse(e.data)); });
  es.addEventListener("memory", (e) => applyMemoryMeta(JSON.parse(e.data)));
  es.addEventListener("clear", (e) => {
    const payload = JSON.parse(e.data);
    messagesEl.innerHTML = "";
    seenIds.clear();
    emptyStateEl.classList.remove("hidden");
    if (payload.message) renderMessage(payload.message);
  });
}

void init();
