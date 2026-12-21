/* Config-driven Gomoku & Doudizhu Game Table UI (OSS Edition) */
(function () {
  function initGameUI(opts) {
    const callGame = opts.callGame;
    const roomConfig = opts.roomConfig;

    const userMeta = roomConfig.user || { id: "user", name: "Host", badge: "H" };
    const agents = roomConfig.agents || [];
    const playersAll = [
      { id: "user", name: userMeta.name, badge: userMeta.badge || "H", avatar: null },
      ...agents.map((a) => ({ id: a.id, name: a.name, badge: a.name[0] || "A", avatar: a.avatar })),
    ];
    const playerMap = Object.fromEntries(playersAll.map((p) => [p.id, p]));

    const layoutEl = document.querySelector(".layout");
    const memoryPaneEl = document.getElementById("memory-pane");
    const gamePaneEl = document.getElementById("game-pane");
    const modeBtns = Array.from(document.querySelectorAll(".mode-btn"));
    const gomokuViewEl = document.getElementById("gomoku-view");
    const ddzViewEl = document.getElementById("ddz-view");
    const aiModeSelects = Array.from(document.querySelectorAll(".game-aimode-select"));

    // Gomoku DOM
    const gmBlackSel = document.getElementById("gm-black");
    const gmWhiteSel = document.getElementById("gm-white");
    const gmBtnStart = document.getElementById("gm-btn-start");
    const gmBtnPause = document.getElementById("gm-btn-pause");
    const gmBtnStop = document.getElementById("gm-btn-stop");
    const gmBannerEl = document.getElementById("gm-banner");
    const gmBlackCard = document.getElementById("gm-card-black");
    const gmWhiteCard = document.getElementById("gm-card-white");
    const gmStepEl = document.getElementById("gm-step-count");
    const gmCanvas = document.getElementById("gomoku-canvas");
    const gmCtx = gmCanvas ? gmCanvas.getContext("2d") : null;

    // Doudizhu DOM
    const ddzChipsWrap = document.getElementById("ddz-player-chips");
    const ddzPresetUser = document.getElementById("ddz-preset-user");
    const ddzPresetAi = document.getElementById("ddz-preset-ai");
    const ddzRevealToggle = document.getElementById("ddz-reveal-toggle");
    const ddzBtnStart = document.getElementById("ddz-btn-start");
    const ddzBtnPause = document.getElementById("ddz-btn-pause");
    const ddzBtnStop = document.getElementById("ddz-btn-stop");
    const ddzBannerEl = document.getElementById("ddz-banner");
    const ddzBottomCardsEl = document.getElementById("ddz-bottom-cards");
    const ddzMultEl = document.getElementById("ddz-mult-badge");
    const ddzSeatLeft = document.getElementById("ddz-seat-left");
    const ddzSeatRight = document.getElementById("ddz-seat-right");
    const ddzSeatBottom = document.getElementById("ddz-seat-bottom");
    const ddzActionBar = document.getElementById("ddz-action-bar");
    const ddzHandEl = document.getElementById("ddz-bottom-hand");
    const ddzFinishOverlay = document.getElementById("ddz-finish-overlay");
    const ddzToastEl = document.getElementById("ddz-toast");

    // Populate Gomoku selects dynamically
    if (gmBlackSel && gmWhiteSel) {
      const optHtml = playersAll.map((p) => `<option value="${p.id}">${p.name}</option>`).join("");
      gmBlackSel.innerHTML = optHtml;
      gmWhiteSel.innerHTML = optHtml;
      gmBlackSel.value = "user";
      gmWhiteSel.value = agents[0] ? agents[0].id : "user";
    }

    // Populate Doudizhu player chips dynamically
    let selectedDdzPlayers = playersAll.slice(0, 3).map((p) => p.id);
    if (ddzChipsWrap) {
      ddzChipsWrap.innerHTML = playersAll
        .map((p) => `<button class="ddz-player-chip" data-player="${p.id}">${p.name}</button>`)
        .join("");
    }
    const ddzPlayerChips = Array.from(document.querySelectorAll(".ddz-player-chip"));

    let currentState = null;
    let selectedCardIds = new Set();
    let lastDdzRoundId = -1;
    let gmHover = null;
    let ddzToastTimer = null;

    function showDdzToast(text) {
      if (!ddzToastEl) return;
      ddzToastEl.textContent = text || "";
      ddzToastEl.classList.toggle("visible", Boolean(text));
      if (ddzToastTimer) clearTimeout(ddzToastTimer);
      if (text) ddzToastTimer = setTimeout(() => ddzToastEl.classList.remove("visible"), 2800);
    }

    function nameOf(pid) {
      return (playerMap[pid] && playerMap[pid].name) || pid;
    }

    function avatarHtml(pid) {
      const p = playerMap[pid];
      if (!p || pid === "user") {
        return `<span class="gp-user-av">${(p && p.badge) || "H"}</span>`;
      }
      return `<img class="gp-av" src="${p.avatar}" alt="${p.name}" />`;
    }

    function syncDdzChipUI() {
      ddzPlayerChips.forEach((btn) => {
        btn.classList.toggle("active", selectedDdzPlayers.includes(btn.dataset.player));
      });
    }

    modeBtns.forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await callGame("config", { activeGame: btn.dataset.mode || "none" });
          if (res && res.game) applyGameState(res.game);
        } catch (err) {
          showDdzToast(String(err));
        }
      });
    });

    aiModeSelects.forEach((sel) => {
      sel.addEventListener("change", async () => {
        const val = sel.value;
        aiModeSelects.forEach((s) => (s.value = val));
        const res = await callGame("config", { aiMode: val });
        if (res && res.game) applyGameState(res.game);
      });
    });

    // Gomoku Canvas
    const BOARD_N = 15;
    const COLS = "ABCDEFGHIJKLMNO";

    function boardMetrics() {
      const size = gmCanvas.width;
      const pad = 28;
      const step = (size - pad * 2) / (BOARD_N - 1);
      return { size, pad, step };
    }

    function drawGomoku() {
      if (!gmCtx || !currentState || !currentState.gomoku) return;
      const g = currentState.gomoku;
      const { size, pad, step } = boardMetrics();

      const bg = gmCtx.createLinearGradient(0, 0, size, size);
      bg.addColorStop(0, "#d7ab6e");
      bg.addColorStop(0.55, "#c89655");
      bg.addColorStop(1, "#b47f41");
      gmCtx.fillStyle = bg;
      gmCtx.fillRect(0, 0, size, size);

      gmCtx.strokeStyle = "rgba(62, 37, 15, 0.45)";
      gmCtx.lineWidth = 2;
      gmCtx.strokeRect(pad - 12, pad - 12, size - (pad - 12) * 2, size - (pad - 12) * 2);

      gmCtx.strokeStyle = "rgba(58, 35, 14, 0.72)";
      gmCtx.lineWidth = 1;
      for (let i = 0; i < BOARD_N; i++) {
        const pos = pad + i * step;
        gmCtx.beginPath();
        gmCtx.moveTo(pad, pos);
        gmCtx.lineTo(size - pad, pos);
        gmCtx.stroke();
        gmCtx.beginPath();
        gmCtx.moveTo(pos, pad);
        gmCtx.lineTo(pos, size - pad);
        gmCtx.stroke();
      }

      gmCtx.fillStyle = "rgba(56, 33, 13, 0.72)";
      gmCtx.font = "600 10px 'Segoe UI', sans-serif";
      gmCtx.textAlign = "center";
      gmCtx.textBaseline = "middle";
      for (let i = 0; i < BOARD_N; i++) {
        const pos = pad + i * step;
        gmCtx.fillText(COLS[i], pos, pad - 18);
        gmCtx.fillText(String(BOARD_N - i), pad - 18, pos);
      }

      gmCtx.fillStyle = "#3a230e";
      for (const [r, c] of [[3, 3], [3, 11], [7, 7], [11, 3], [11, 11]]) {
        gmCtx.beginPath();
        gmCtx.arc(pad + c * step, pad + r * step, 3.3, 0, Math.PI * 2);
        gmCtx.fill();
      }

      const stoneR = step * 0.43;
      const board = g.board || [];
      for (let r = 0; r < BOARD_N; r++) {
        const row = board[r] || [];
        for (let c = 0; c < BOARD_N; c++) {
          const val = row[c];
          if (!val) continue;
          const x = pad + c * step;
          const y = pad + r * step;
          gmCtx.save();
          gmCtx.shadowColor = "rgba(0, 0, 0, 0.42)";
          gmCtx.shadowBlur = 4;
          gmCtx.shadowOffsetX = 1.5;
          gmCtx.shadowOffsetY = 2;
          const grad = gmCtx.createRadialGradient(x - stoneR * 0.32, y - stoneR * 0.32, stoneR * 0.12, x, y, stoneR);
          if (val === 1) {
            grad.addColorStop(0, "#5b6478");
            grad.addColorStop(0.35, "#232833");
            grad.addColorStop(1, "#090b10");
          } else {
            grad.addColorStop(0, "#ffffff");
            grad.addColorStop(0.65, "#e7ebf3");
            grad.addColorStop(1, "#bcc4d4");
          }
          gmCtx.fillStyle = grad;
          gmCtx.beginPath();
          gmCtx.arc(x, y, stoneR, 0, Math.PI * 2);
          gmCtx.fill();
          gmCtx.restore();
        }
      }

      if (g.lastMove && g.lastMove.r >= 0) {
        gmCtx.fillStyle = "#f43f5e";
        gmCtx.beginPath();
        gmCtx.arc(pad + g.lastMove.c * step, pad + g.lastMove.r * step, 3.6, 0, Math.PI * 2);
        gmCtx.fill();
      }

      if (Array.isArray(g.winLine) && g.winLine.length >= 5) {
        const first = g.winLine[0];
        const last = g.winLine[g.winLine.length - 1];
        gmCtx.save();
        gmCtx.strokeStyle = "#fde047";
        gmCtx.lineWidth = 4;
        gmCtx.lineCap = "round";
        gmCtx.shadowColor = "rgba(250, 204, 21, 0.85)";
        gmCtx.shadowBlur = 10;
        gmCtx.beginPath();
        gmCtx.moveTo(pad + first[1] * step, pad + first[0] * step);
        gmCtx.lineTo(pad + last[1] * step, pad + last[0] * step);
        gmCtx.stroke();
        gmCtx.restore();
      }

      if (gmHover && g.status === "playing" && g.currentPlayer === "user" && board[gmHover.r] && board[gmHover.r][gmHover.c] === 0) {
        gmCtx.save();
        gmCtx.globalAlpha = 0.48;
        gmCtx.fillStyle = g.turnColor === 1 ? "#151924" : "#f8fafc";
        gmCtx.beginPath();
        gmCtx.arc(pad + gmHover.c * step, pad + gmHover.r * step, stoneR, 0, Math.PI * 2);
        gmCtx.fill();
        gmCtx.restore();
      }
    }

    function canvasEventToCell(ev) {
      const rect = gmCanvas.getBoundingClientRect();
      const x = (ev.clientX - rect.left) * (gmCanvas.width / rect.width);
      const y = (ev.clientY - rect.top) * (gmCanvas.height / rect.height);
      const { pad, step } = boardMetrics();
      const c = Math.round((x - pad) / step);
      const r = Math.round((y - pad) / step);
      return r >= 0 && r < BOARD_N && c >= 0 && c < BOARD_N ? { r, c } : null;
    }

    if (gmCanvas) {
      gmCanvas.addEventListener("mousemove", (ev) => {
        const cell = canvasEventToCell(ev);
        if ((cell && (!gmHover || gmHover.r !== cell.r || gmHover.c !== cell.c)) || (!cell && gmHover)) {
          gmHover = cell;
          drawGomoku();
        }
      });
      gmCanvas.addEventListener("mouseleave", () => { gmHover = null; drawGomoku(); });
      gmCanvas.addEventListener("click", async (ev) => {
        if (!currentState || !currentState.gomoku) return;
        const g = currentState.gomoku;
        if (g.status !== "playing" || g.currentPlayer !== "user") return;
        const cell = canvasEventToCell(ev);
        if (!cell || g.board[cell.r][cell.c] !== 0) return;
        try {
          const res = await callGame("gomoku_move", cell);
          if (res && res.game) applyGameState(res.game);
        } catch (err) {
          if (gmBannerEl) gmBannerEl.textContent = String(err);
        }
      });
    }

    gmBtnStart?.addEventListener("click", async () => {
      if (gmBlackSel.value === gmWhiteSel.value) {
        gmBannerEl.textContent = "黑方和白方不能选同一个人";
        return;
      }
      try {
        const res = await callGame("gomoku_start", { black: gmBlackSel.value, white: gmWhiteSel.value });
        if (res && res.game) applyGameState(res.game);
      } catch (err) {
        gmBannerEl.textContent = String(err);
      }
    });
    gmBtnPause?.addEventListener("click", async () => {
      if (!currentState) return;
      const res = await callGame("config", { paused: !currentState.paused });
      if (res && res.game) applyGameState(res.game);
    });
    gmBtnStop?.addEventListener("click", async () => {
      const res = await callGame("gomoku_stop", {});
      if (res && res.game) applyGameState(res.game);
    });

    function renderGomokuPanel(state) {
      const g = state.gomoku;
      if (!g) return;
      if (g.status !== "idle") {
        if (gmBlackSel) gmBlackSel.value = g.black;
        if (gmWhiteSel) gmWhiteSel.value = g.white;
      }
      const renderCard = (el, pid, stoneCls, roleLbl) => {
        if (!el) return;
        const isTurn = g.status === "playing" && g.currentPlayer === pid;
        const isThinking = state.aiThinking === pid && state.activeGame === "gomoku";
        const isWinner = g.status === "finished" && g.winner === pid;
        el.className = `gm-player-card ${isTurn ? "active" : ""} ${isWinner ? "winner" : ""}`;
        el.innerHTML = `
          ${avatarHtml(pid)}
          <div>
            <div class="gm-p-name">${nameOf(pid)} ${isWinner ? "🏆" : ""}</div>
            <div class="gm-p-sub"><span class="stone-dot ${stoneCls}"></span>${roleLbl}${isThinking ? " · 思考中…" : isTurn ? " · 落子回合" : ""}</div>
          </div>`;
      };
      renderCard(gmBlackCard, g.black, "black", "黑先");
      renderCard(gmWhiteCard, g.white, "white", "白后");
      if (gmStepEl) {
        gmStepEl.textContent = g.status === "idle" ? "待开局" : g.status === "finished" ? (g.winner === "draw" ? "平局" : `${g.winnerName} 胜 · ${g.moveCount} 手`) : `第 ${g.moveCount} 手`;
      }
      if (gmBannerEl) {
        gmBannerEl.textContent = g.status === "idle" ? "选好黑/白双方，点「开始对局」就能边下边聊！" : (state.lastBanner || "");
      }
      if (gmBtnPause) {
        gmBtnPause.textContent = state.paused ? "▶ 继续" : "⏸ 暂停";
        gmBtnPause.disabled = g.status !== "playing";
      }
      drawGomoku();
    }

    // Doudizhu
    ddzPlayerChips.forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.player;
        if (!pid) return;
        if (selectedDdzPlayers.includes(pid)) {
          if (selectedDdzPlayers.length <= 1) return;
          selectedDdzPlayers = selectedDdzPlayers.filter((x) => x !== pid);
        } else {
          selectedDdzPlayers = selectedDdzPlayers.length >= 3 ? [...selectedDdzPlayers.slice(1), pid] : [...selectedDdzPlayers, pid];
        }
        syncDdzChipUI();
      });
    });

    ddzPresetUser?.addEventListener("click", () => {
      selectedDdzPlayers = ["user", ...agents.slice(0, 2).map((a) => a.id)].slice(0, 3);
      syncDdzChipUI();
    });
    ddzPresetAi?.addEventListener("click", () => {
      if (agents.length >= 3) {
        selectedDdzPlayers = agents.slice(0, 3).map((a) => a.id);
        syncDdzChipUI();
      } else {
        showDdzToast("至少配置 3 个 Agent 才能全 AI 围观哦");
      }
    });
    ddzRevealToggle?.addEventListener("change", async () => {
      const res = await callGame("config", { revealAll: ddzRevealToggle.checked });
      if (res && res.game) applyGameState(res.game);
    });
    ddzBtnStart?.addEventListener("click", async () => {
      if (selectedDdzPlayers.length !== 3) {
        showDdzToast("请正好选择 3 位参赛成员");
        return;
      }
      selectedCardIds.clear();
      try {
        const revealArg = selectedDdzPlayers.includes("user") ? Boolean(ddzRevealToggle && ddzRevealToggle.checked) : true;
        const res = await callGame("ddz_start", { players: selectedDdzPlayers, revealAll: revealArg });
        if (res && res.game) applyGameState(res.game);
      } catch (err) {
        showDdzToast(String(err));
      }
    });
    ddzBtnPause?.addEventListener("click", async () => {
      if (!currentState) return;
      const res = await callGame("config", { paused: !currentState.paused });
      if (res && res.game) applyGameState(res.game);
    });
    ddzBtnStop?.addEventListener("click", async () => {
      selectedCardIds.clear();
      const res = await callGame("ddz_stop", {});
      if (res && res.game) applyGameState(res.game);
    });

    function cardHtml(card, optsCard = {}) {
      const isJoker = card.rank >= 16;
      const cls = [
        "p-card",
        optsCard.mini ? "mini" : "",
        optsCard.tiny ? "tiny" : "",
        card.red ? "red" : "blk",
        isJoker ? (card.rank === 17 ? "joker-big" : "joker-small") : "",
        optsCard.selected ? "selected" : "",
        optsCard.interactive ? "interactive" : "",
      ].filter(Boolean).join(" ");
      const topRank = isJoker ? (card.rank === 17 ? "大王" : "小王") : card.label;
      const suit = isJoker ? (card.rank === 17 ? "👑" : "🃏") : card.suit;
      return `<div class="${cls}" data-card-id="${card.id}"><span class="pc-rank">${topRank}</span><span class="pc-suit">${suit}</span></div>`;
    }

    function renderPlayBubble(tp) {
      if (!tp) return `<div class="ddz-played-empty"></div>`;
      if (tp.action === "pass") return `<div class="ddz-pass-tag">不出</div>`;
      if (tp.action === "bid") return `<div class="ddz-bid-tag">${tp.text}</div>`;
      const cards = (tp.cards || []).map((c) => cardHtml(c, { mini: true })).join("");
      return `<div class="ddz-played-wrap"><div class="ddz-played-cards">${cards}</div><div class="ddz-played-label">${tp.text || ""}</div></div>`;
    }

    function renderSideSeat(el, pid, d, state) {
      if (!el) return;
      if (!pid || d.status === "idle") {
        el.innerHTML = `<div class="ddz-seat-placeholder">等待入座</div>`;
        return;
      }
      const count = (d.handCounts && d.handCounts[pid]) || 0;
      const isTurn = (d.status === "bidding" || d.status === "playing") && d.currentPlayer === pid;
      const isThinking = state.aiThinking === pid && state.activeGame === "doudizhu";
      const roleTag = d.landlord
        ? (d.landlord === pid ? `<span class="role-chip landlord">👑 地主</span>` : `<span class="role-chip farmer">🌾 农民</span>`)
        : "";
      const visibleHand = (d.hands && d.hands[pid]) || [];
      const handStrip = visibleHand.length
        ? `<div class="ddz-open-hand">${visibleHand.map((c) => cardHtml(c, { tiny: true })).join("")}</div>`
        : (count > 0 ? `<div class="ddz-back-stack">${'<span class="p-back"></span>'.repeat(Math.min(count, 8))}</div>` : "");
      el.className = `ddz-side-seat ${isTurn ? "active" : ""}`;
      el.innerHTML = `
        <div class="ddz-seat-head">
          ${avatarHtml(pid)}
          <div>
            <div class="ddz-seat-name">${nameOf(pid)} ${roleTag}</div>
            <div class="ddz-seat-count ${count > 0 && count <= 2 ? "alert" : ""}">剩 ${count} 张${isThinking ? " · 思考中…" : ""}</div>
          </div>
        </div>
        ${handStrip}
        <div class="ddz-seat-play">${renderPlayBubble(d.tablePlays && d.tablePlays[pid])}</div>`;
    }

    function renderDoudizhuPanel(state) {
      const d = state.doudizhu;
      if (!d) return;
      if (d.roundId !== lastDdzRoundId) { lastDdzRoundId = d.roundId; selectedCardIds.clear(); }
      if (d.status !== "idle" && Array.isArray(d.players) && d.players.length === 3) {
        selectedDdzPlayers = [...d.players];
        syncDdzChipUI();
      }
      if (ddzRevealToggle) ddzRevealToggle.checked = Boolean(d.revealAll);
      if (ddzBtnPause) {
        ddzBtnPause.textContent = state.paused ? "▶ 继续" : "⏸ 暂停";
        ddzBtnPause.disabled = d.status !== "bidding" && d.status !== "playing";
      }
      if (ddzMultEl) ddzMultEl.textContent = `倍率 ×${d.multiplier || 1}${d.bombCount ? ` · 💣×${d.bombCount}` : ""}`;
      if (ddzBottomCardsEl) {
        ddzBottomCardsEl.innerHTML = (d.bottomCards && d.bottomCards.length)
          ? d.bottomCards.map((c) => cardHtml(c, { tiny: true })).join("")
          : (d.status !== "idle" ? `<span class="p-back mini"></span><span class="p-back mini"></span><span class="p-back mini"></span>` : `<span class="ddz-bottom-hint">底牌 3 张</span>`);
      }
      if (ddzBannerEl) {
        ddzBannerEl.textContent = d.status === "idle" ? "勾选 3 位玩家，点「发牌开桌」立刻开打！" : (state.lastBanner || "");
      }

      const seats = d.status === "idle" ? selectedDdzPlayers : d.players || [];
      const [pBottom, pRight, pLeft] = seats;
      renderSideSeat(ddzSeatLeft, pLeft, d, state);
      renderSideSeat(ddzSeatRight, pRight, d, state);

      if (ddzSeatBottom) {
        if (d.status === "idle" || !pBottom) {
          ddzSeatBottom.innerHTML = `<div class="ddz-seat-placeholder">点击上方「发牌开桌」开始新一局 🃏</div>`;
        } else {
          const count = (d.handCounts && d.handCounts[pBottom]) || 0;
          const isTurn = (d.status === "bidding" || d.status === "playing") && d.currentPlayer === pBottom;
          const isThinking = state.aiThinking === pBottom && state.activeGame === "doudizhu";
          const roleTag = d.landlord ? (d.landlord === pBottom ? `<span class="role-chip landlord">👑 地主</span>` : `<span class="role-chip farmer">🌾 农民</span>`) : "";
          ddzSeatBottom.innerHTML = `
            <div class="ddz-bottom-play">${renderPlayBubble(d.tablePlays && d.tablePlays[pBottom])}</div>
            <div class="ddz-bottom-bar ${isTurn ? "active" : ""}">
              ${avatarHtml(pBottom)}
              <span class="ddz-seat-name">${nameOf(pBottom)} ${roleTag}</span>
              <span class="ddz-seat-count ${count > 0 && count <= 2 ? "alert" : ""}">剩 ${count} 张${isThinking ? " · 思考中…" : isTurn && pBottom === "user" ? " · 轮到你啦！" : ""}</span>
            </div>`;
        }
      }

      if (ddzActionBar) {
        const isUserTurn = pBottom === "user" && d.currentPlayer === "user";
        if (isUserTurn && d.status === "bidding") {
          const hb = d.highestBid || 0;
          ddzActionBar.innerHTML = `
            <button class="ddz-act-btn ghost" data-bid="0">不叫</button>
            <button class="ddz-act-btn" data-bid="1" ${hb >= 1 ? "disabled" : ""}>1 分</button>
            <button class="ddz-act-btn" data-bid="2" ${hb >= 2 ? "disabled" : ""}>2 分</button>
            <button class="ddz-act-btn primary" data-bid="3" ${hb >= 3 ? "disabled" : ""}>3 分抢地主！</button>`;
          ddzActionBar.querySelectorAll("[data-bid]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              try {
                const res = await callGame("ddz_bid", { score: Number(btn.dataset.bid) });
                if (res && res.game) applyGameState(res.game);
              } catch (err) { showDdzToast(String(err)); }
            });
          });
        } else if (isUserTurn && d.status === "playing") {
          const selCount = selectedCardIds.size;
          ddzActionBar.innerHTML = `
            <button class="ddz-act-btn primary" id="ddz-do-play" ${selCount === 0 ? "disabled" : ""}>出牌${selCount ? ` (${selCount})` : ""}</button>
            <button class="ddz-act-btn ghost" id="ddz-do-pass" ${!d.canPass ? "disabled" : ""}>不出</button>
            <button class="ddz-act-btn soft" id="ddz-do-hint">💡 提示</button>
            <button class="ddz-act-btn ghost" id="ddz-do-clear" ${selCount === 0 ? "disabled" : ""}>重选</button>`;
          document.getElementById("ddz-do-play")?.addEventListener("click", async () => {
            try {
              const res = await callGame("ddz_play", { cardIds: Array.from(selectedCardIds) });
              selectedCardIds.clear();
              if (res && res.game) applyGameState(res.game);
            } catch (err) { showDdzToast(String(err)); }
          });
          document.getElementById("ddz-do-pass")?.addEventListener("click", async () => {
            try {
              selectedCardIds.clear();
              const res = await callGame("ddz_pass", {});
              if (res && res.game) applyGameState(res.game);
            } catch (err) { showDdzToast(String(err)); }
          });
          document.getElementById("ddz-do-hint")?.addEventListener("click", async () => {
            try {
              const hint = await callGame("ddz_hint", {});
              if (hint.action === "pass") {
                selectedCardIds.clear();
                renderDoudizhuPanel(currentState);
                showDdzToast("建议本轮先「不出」保留实力");
              } else if (Array.isArray(hint.cardIds) && hint.cardIds.length) {
                selectedCardIds = new Set(hint.cardIds);
                renderDoudizhuPanel(currentState);
                showDdzToast(`推荐：${hint.label || ""}`);
              } else {
                showDdzToast(hint.label || "没有可压制的牌");
              }
            } catch (err) { showDdzToast(String(err)); }
          });
          document.getElementById("ddz-do-clear")?.addEventListener("click", () => {
            selectedCardIds.clear();
            renderDoudizhuPanel(currentState);
          });
        } else {
          ddzActionBar.innerHTML = "";
        }
      }

      if (ddzHandEl) {
        const bottomCards = (d.hands && pBottom && d.hands[pBottom]) || [];
        const validSet = new Set(bottomCards.map((c) => c.id));
        for (const cid of Array.from(selectedCardIds)) if (!validSet.has(cid)) selectedCardIds.delete(cid);
        const canSelect = pBottom === "user" && d.status === "playing";
        ddzHandEl.innerHTML = bottomCards.map((c) => cardHtml(c, { interactive: canSelect, selected: selectedCardIds.has(c.id) })).join("");
        if (canSelect) {
          ddzHandEl.querySelectorAll(".p-card.interactive").forEach((el) => {
            el.addEventListener("click", () => {
              const cid = el.dataset.cardId;
              if (!cid) return;
              if (selectedCardIds.has(cid)) selectedCardIds.delete(cid);
              else selectedCardIds.add(cid);
              renderDoudizhuPanel(currentState);
            });
          });
        }
      }

      if (ddzFinishOverlay) {
        if (d.status === "finished") {
          const sideTitle = d.winnerSide === "landlord" ? "👑 地主获胜！" : "🎉 农民联手翻盘！";
          ddzFinishOverlay.classList.remove("hidden");
          ddzFinishOverlay.innerHTML = `
            <div class="ddz-finish-card">
              <div class="ddz-finish-title">${sideTitle}</div>
              <div class="ddz-finish-sub">${d.winnerPlayerName} 率先走完 · 最终倍率 ×${d.multiplier}</div>
              <button class="ddz-act-btn primary" id="ddz-again-btn">🃏 再来一局</button>
            </div>`;
          document.getElementById("ddz-again-btn")?.addEventListener("click", () => ddzBtnStart?.click());
        } else {
          ddzFinishOverlay.classList.add("hidden");
        }
      }
    }

    function applyGameState(state) {
      if (!state) return;
      const prevMode = currentState ? currentState.activeGame : "none";
      currentState = state;
      const mode = state.activeGame || "none";
      modeBtns.forEach((btn) => btn.classList.toggle("active", (btn.dataset.mode || "none") === mode));
      aiModeSelects.forEach((sel) => { if (state.aiMode) sel.value = state.aiMode; });

      const inGame = mode === "gomoku" || mode === "doudizhu";
      layoutEl?.classList.toggle("game-active", inGame);
      gamePaneEl?.classList.toggle("hidden", !inGame);
      gomokuViewEl?.classList.toggle("hidden", mode !== "gomoku");
      ddzViewEl?.classList.toggle("hidden", mode !== "doudizhu");
      if (inGame && prevMode === "none") memoryPaneEl?.classList.add("collapsed");

      if (mode === "gomoku") renderGomokuPanel(state);
      else if (mode === "doudizhu") renderDoudizhuPanel(state);
    }

    syncDdzChipUI();
    return { applyGameState };
  }

  window.initGameUI = initGameUI;
})();
