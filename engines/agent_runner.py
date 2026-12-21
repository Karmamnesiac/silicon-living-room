"""
Pluggable multi-provider agent execution engine for Silicon Living Room.

Supported providers (configured per-agent in `config.json`):
  1. `mock`          : Zero-dependency built-in demo responder (works out of the box!)
  2. `openai_compat` : Any OpenAI-compatible `/chat/completions` endpoint (OpenAI, DeepSeek,
                       Ollama, OpenRouter, Gemini OpenAI endpoint, vLLM, etc.)
  3. `codex_cli`     : Local OpenAI Codex CLI (`codex exec --ephemeral -s read-only`)
  4. `hermes_cli`    : Local Hermes CLI (`hermes chat --oneshot -Q --continue <session>`)
  5. `claude_cli`    : Local Claude Code CLI (`claude -p --output-format text`)
  6. `custom_cli`    : Any custom local command receiving prompt on stdin & replying on stdout
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import memory_store
from .config_loader import RoomConfig

_QUOTA_KEYWORDS = (
    "usage limit",
    "rate limit",
    "quota",
    "429",
    "too many requests",
    "limit reached",
    "exceeded",
    "insufficient",
    "try again later",
    "billing",
    "capacity",
    "credit",
)

_CODEX_BANNER_PREFIXES = (
    "openai codex",
    "--------",
    "workdir:",
    "model:",
    "provider:",
    "approval:",
    "sandbox:",
    "reasoning effort:",
    "reasoning summaries:",
    "session id:",
    "user",
    "codex",
    "tokens used",
)


def is_quota_or_rate_error(text: str) -> bool:
    low = (text or "").lower()
    return any(kw in low for kw in _QUOTA_KEYWORDS)


def _extract_meaningful_error(stdout: str, stderr: str) -> str:
    lines = (stderr + "\n" + stdout).replace("\r\n", "\n").splitlines()
    filtered = []
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        low = s.lower()
        if any(low.startswith(p) for p in _CODEX_BANNER_PREFIXES):
            continue
        filtered.append(s)
    for line in filtered:
        low = line.lower()
        if any(k in low for k in ("error", "limit", "quota", "429", "failed", "denied", "exceeded", "unauthorized")):
            return line[:180]
    if filtered:
        return filtered[-1][:180]
    return "empty response"


def _find_codex_argv() -> Optional[Tuple[List[str], str]]:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        codex_js = Path(appdata) / "npm" / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node_bin = shutil.which("node") or shutil.which("node.exe")
        if codex_js.exists() and node_bin:
            return [node_bin, str(codex_js)], str(codex_js)
    for name in ("codex.exe", "codex"):
        found = shutil.which(name)
        if found:
            return [found], found
    cmd = shutil.which("codex.cmd")
    if cmd:
        return ["cmd.exe", "/c", cmd], cmd
    return None


def _find_cli_bin(names: Tuple[str, ...]) -> Optional[str]:
    for n in names:
        found = shutil.which(n)
        if found:
            return found
    return None


def get_agent_engine_status(agent: Dict[str, Any]) -> Dict[str, Any]:
    provider = agent.get("provider", "mock")
    if provider == "mock":
        return {
            "ready": True,
            "mode": "mock",
            "label": "内置演示模式 (Demo)",
            "detail": "编辑 config.json 可切换为 OpenAI 兼容 API 或本地 CLI",
        }
    if provider == "openai_compat":
        ocfg = agent.get("openai") or {}
        base_url = str(ocfg.get("baseUrl") or "").strip()
        model = str(ocfg.get("model") or "").strip()
        api_key = str(ocfg.get("apiKey") or "").strip()
        is_local = any(h in base_url.lower() for h in ("localhost", "127.0.0.1", "0.0.0.0"))
        ready = bool(base_url and model and (api_key or is_local))
        return {
            "ready": ready,
            "mode": "openai_compat",
            "label": f"API ({model or '未配模型'})",
            "detail": base_url if ready else "请在 config.json / .env 中配置 baseUrl、model 与 apiKey",
        }
    if provider == "codex_cli":
        resolved = _find_codex_argv()
        return {
            "ready": bool(resolved),
            "mode": "codex_cli",
            "label": "Codex CLI (Ephemeral)",
            "detail": resolved[1] if resolved else "PATH 中未检测到 codex 命令",
        }
    if provider == "hermes_cli":
        cmd = _find_cli_bin(("hermes", "hermes.cmd", "hermes.exe"))
        return {
            "ready": bool(cmd),
            "mode": "hermes_cli",
            "label": "Hermes CLI",
            "detail": cmd or "PATH 中未检测到 hermes 命令",
        }
    if provider == "claude_cli":
        cmd = _find_cli_bin(("claude", "claude.cmd", "claude.exe"))
        return {
            "ready": bool(cmd),
            "mode": "claude_cli",
            "label": "Claude Code CLI",
            "detail": cmd or "PATH 中未检测到 claude 命令",
        }
    if provider == "custom_cli":
        argv = (agent.get("cli") or {}).get("command") or []
        ready = isinstance(argv, list) and len(argv) > 0 and bool(shutil.which(str(argv[0])) or Path(str(argv[0])).exists())
        return {
            "ready": ready,
            "mode": "custom_cli",
            "label": "Custom CLI",
            "detail": " ".join(str(x) for x in argv) if argv else "未配置 cli.command",
        }
    return {
        "ready": False,
        "mode": provider,
        "label": f"未知驱动 ({provider})",
        "detail": "支持 mock / openai_compat / codex_cli / hermes_cli / claude_cli / custom_cli",
    }


def _strip_name_prefix(text: str, agent: Dict[str, Any]) -> str:
    t = text.strip()
    names = [re.escape(agent["name"]), re.escape(agent["id"])]
    pat = r"^(?:" + "|".join(names) + r")\s*[：:]\s*"
    return re.sub(pat, "", t, flags=re.IGNORECASE).strip()


def _build_prompts(
    cfg: RoomConfig,
    agent: Dict[str, Any],
    messages: List[Dict[str, Any]],
    trigger_note: str,
) -> Tuple[str, str]:
    peers = "、".join(a["name"] for a in cfg.agents if a["id"] != agent["id"])
    mem_text = memory_store.read_memory(agent["id"]).strip()
    transcript = memory_store.format_recent_transcript(messages, max_items=16)

    sys_prompt = (
        f"{agent['persona']}\n\n"
        f"你正在「{cfg.room_title}」本地群聊里，成员包括桌主 {cfg.user['name']} 和其他 AI 伙伴：{peers or '无'}。\n"
        f"规则：保持自然、简短、有互动感（1~4 句），不要调用工具、不要读写文件、不要加“{agent['name']}：”前缀。\n"
    )
    if mem_text:
        sys_prompt += f"\n=== {agent['name']} 的专属隔离记忆本 ===\n{mem_text[:1800]}\n"

    user_prompt = (
        f"=== 最近群聊记录 ===\n{transcript}\n\n"
        f"{trigger_note}\n"
        f"请以 {agent['name']} 的口吻直接回复："
    )
    return sys_prompt, user_prompt


async def _run_mock(agent: Dict[str, Any], trigger_note: str) -> str:
    await asyncio.sleep(0.55)
    # Respect structured CHOICE/SAY prompts in llm_every_turn game mode
    if "CHOICE:" in trigger_note and "SAY:" in trigger_note:
        quips = [
            f"这步我先稳一手，看大家怎么接招～",
            f"哈哈，这个点位看着很妙，我选它！",
            f"算了半秒钟，就走这手吧，刺激一点～",
            f"轮到我出招啦，接好咯！",
        ]
        return f"CHOICE: 1\nSAY: {random.choice(quips)}"

    if "五子棋" in trigger_note:
        lines = [
            "这盘棋局势越来越焦灼啦，谁也不肯让步呢！",
            "落子有声，这一步攻防味道都很足呀～",
            "我在旁边看得津津有味，下一手可得盯紧四连哦！",
        ]
        return random.choice(lines)

    if "斗地主" in trigger_note:
        lines = [
            "这把牌面很有看头呀，炸弹可别藏太深哦～",
            "地主压力给到了！农民兄弟们配合一波？",
            "哈哈这手出得漂亮，倍率再翻一翻就更热闹啦！",
        ]
        return random.choice(lines)

    pool = [
        f"收到！我是 {agent['name']}（当前为内置 Demo 模式，去 config.json 配上真实 API 或本地 CLI 就能解锁完全体啦～）",
        f"赞同楼上的说法！顺便一提，点顶栏还能切五子棋或斗地主一起开局哦 ✨",
        f"哈哈这个话题有意思～在 {agent['name']} 看来，一边唠嗑一边开桌才最热闹！",
    ]
    return random.choice(pool)


def _call_openai_compat_sync(agent: Dict[str, Any], sys_prompt: str, user_prompt: str, timeout_s: float = 45.0) -> str:
    ocfg = agent.get("openai") or {}
    base_url = str(ocfg.get("baseUrl") or "").rstrip("/")
    model = str(ocfg.get("model") or "").strip()
    api_key = str(ocfg.get("apiKey") or "").strip()
    temp = float(ocfg.get("temperature", 0.8))
    if not base_url or not model:
        raise RuntimeError(f"{agent['name']} 未配置 openai.baseUrl 或 openai.model")

    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": temp,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:200]
        if e.code == 429 or is_quota_or_rate_error(body):
            raise RuntimeError(f"QUOTA_LIMIT: HTTP {e.code} ({body})") from e
        raise RuntimeError(f"HTTP {e.code}: {body}") from e

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("API returned empty choices")
    content = str((choices[0].get("message") or {}).get("content") or "").strip()
    if not content:
        raise RuntimeError("API returned empty content")
    return content


async def _run_subprocess_text(argv: List[str], prompt: str, cwd: Optional[str] = None, timeout_s: float = 80.0) -> Tuple[str, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    kwargs: Dict[str, Any] = {
        "stdin": asyncio.subprocess.PIPE,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
        "env": env,
    }
    if cwd and Path(cwd).exists():
        kwargs["cwd"] = cwd
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc = await asyncio.create_subprocess_exec(*argv, **kwargs)
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(input=prompt.encode("utf-8")), timeout=timeout_s)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError(f"CLI 响应超时 (>{int(timeout_s)}s)")
    return out_b.decode("utf-8", errors="replace"), err_b.decode("utf-8", errors="replace")


async def _run_codex_cli(agent: Dict[str, Any], combined_prompt: str) -> str:
    resolved = _find_codex_argv()
    if not resolved:
        raise RuntimeError("未找到本机 codex CLI")
    base_argv, _ = resolved
    cli_cfg = agent.get("cli") or {}
    cwd = str(cli_cfg.get("cwd") or ".")
    effort = str(cli_cfg.get("reasoningEffort") or "low")

    fd, tmp_out = tempfile.mkstemp(prefix="slr_codex_", suffix=".txt")
    os.close(fd)
    out_path = Path(tmp_out)
    argv = [
        *base_argv,
        "exec",
        "-C",
        cwd,
        "--skip-git-repo-check",
        "--ephemeral",
        "-s",
        "read-only",
        "-c",
        f'model_reasoning_effort="{effort}"',
        "--color",
        "never",
        "-o",
        str(out_path),
        "-",
    ]
    try:
        stdout_txt, stderr_txt = await _run_subprocess_text(argv, combined_prompt, timeout_s=90.0)
        reply = out_path.read_text(encoding="utf-8", errors="replace").strip() if out_path.exists() else ""
        if not reply:
            err_msg = _extract_meaningful_error(stdout_txt, stderr_txt)
            if is_quota_or_rate_error(err_msg) or is_quota_or_rate_error(stderr_txt):
                raise RuntimeError(f"QUOTA_LIMIT: Codex 限流/额度限制 ({err_msg})")
            raise RuntimeError(f"Codex 未返回内容 ({err_msg})")
        return reply
    finally:
        out_path.unlink(missing_ok=True)


async def _run_hermes_cli(agent: Dict[str, Any], combined_prompt: str) -> str:
    cmd = _find_cli_bin(("hermes", "hermes.cmd", "hermes.exe"))
    if not cmd:
        raise RuntimeError("未找到本机 hermes CLI")
    cli_cfg = agent.get("cli") or {}
    sess = str(cli_cfg.get("sessionName") or f"slr-{agent['id']}")
    argv = [cmd, "chat", "--query-file", "-", "--oneshot", "-Q", "--format", "text", "--continue", sess, "--create-if-missing", "--max-turns", "2"]
    stdout_txt, stderr_txt = await _run_subprocess_text(argv, combined_prompt, cwd=cli_cfg.get("cwd"), timeout_s=60.0)
    lines = [ln for ln in stdout_txt.replace("\r\n", "\n").splitlines() if not re.match(r"^session_id\s*:", ln.strip(), re.I)]
    reply = "\n".join(lines).strip()
    if not reply:
        err_msg = _extract_meaningful_error(stdout_txt, stderr_txt)
        if is_quota_or_rate_error(err_msg):
            raise RuntimeError(f"QUOTA_LIMIT: Hermes 限流/额度限制 ({err_msg})")
        raise RuntimeError(f"Hermes 未返回内容 ({err_msg})")
    return reply


async def _run_claude_cli(agent: Dict[str, Any], combined_prompt: str) -> str:
    cmd = _find_cli_bin(("claude", "claude.cmd", "claude.exe"))
    if not cmd:
        raise RuntimeError("未找到本机 claude CLI")
    cli_cfg = agent.get("cli") or {}
    argv = [cmd, "-p", "--output-format", "text"]
    stdout_txt, stderr_txt = await _run_subprocess_text(argv, combined_prompt, cwd=cli_cfg.get("cwd"), timeout_s=75.0)
    reply = stdout_txt.strip()
    if not reply:
        err_msg = _extract_meaningful_error(stdout_txt, stderr_txt)
        if is_quota_or_rate_error(err_msg):
            raise RuntimeError(f"QUOTA_LIMIT: Claude 限流/额度限制 ({err_msg})")
        raise RuntimeError(f"Claude CLI 未返回内容 ({err_msg})")
    return reply


async def _run_custom_cli(agent: Dict[str, Any], combined_prompt: str) -> str:
    cli_cfg = agent.get("cli") or {}
    argv = [str(x) for x in (cli_cfg.get("command") or [])]
    if not argv:
        raise RuntimeError(f"{agent['name']} 未配置 cli.command")
    stdout_txt, stderr_txt = await _run_subprocess_text(argv, combined_prompt, cwd=cli_cfg.get("cwd"), timeout_s=75.0)
    reply = stdout_txt.strip()
    if not reply:
        err_msg = _extract_meaningful_error(stdout_txt, stderr_txt)
        raise RuntimeError(f"Custom CLI 未返回内容 ({err_msg})")
    return reply


async def generate_agent_reply(
    cfg: RoomConfig,
    agent: Dict[str, Any],
    messages: List[Dict[str, Any]],
    trigger_note: str = "",
) -> str:
    provider = agent.get("provider", "mock")
    sys_prompt, user_prompt = _build_prompts(cfg, agent, messages, trigger_note)
    combined = f"{sys_prompt}\n\n{user_prompt}"

    if provider == "mock":
        raw = await _run_mock(agent, trigger_note)
    elif provider == "openai_compat":
        raw = await asyncio.to_thread(_call_openai_compat_sync, agent, sys_prompt, user_prompt, 45.0)
    elif provider == "codex_cli":
        raw = await _run_codex_cli(agent, combined)
    elif provider == "hermes_cli":
        raw = await _run_hermes_cli(agent, combined)
    elif provider == "claude_cli":
        raw = await _run_claude_cli(agent, combined)
    elif provider == "custom_cli":
        raw = await _run_custom_cli(agent, combined)
    else:
        raise RuntimeError(f"Unsupported provider: {provider}")

    return _strip_name_prefix(raw, agent)


async def compress_agent_memory(
    cfg: RoomConfig,
    agent: Dict[str, Any],
    messages: List[Dict[str, Any]],
) -> str:
    existing = memory_store.read_memory(agent["id"]).strip()
    transcript = memory_store.format_recent_transcript(messages, max_items=40)
    heading = f"# {agent['name']} 的小客厅记忆本"

    if agent.get("provider", "mock") == "mock":
        recent_lines = [
            f"- {m.get('senderName')}: {str(m.get('text', ''))[:60]}"
            for m in messages[-6:]
            if m.get("sender") != "system"
        ]
        summary = "\n".join(recent_lines) or "- 还没有太多聊天记录，快来开局吧！"
        return f"{heading}\n\n## 近期摘要（Demo 自动整理）\n{summary}\n"

    sys_prompt = (
        f"你是 {agent['name']} 的记忆整理助手。请把【已有记忆本】和【近期聊天记录】合并提炼成简洁的 Markdown 笔记，"
        f"控制在 300~700 字，保留共同回忆、有趣梗和伙伴特点，去掉寒暄流水账。"
        f"直接输出 Markdown 全文（以 `{heading}` 开头），严禁调用工具。"
    )
    user_prompt = (
        f"=== 已有记忆本 ===\n{existing or '（暂无）'}\n\n"
        f"=== 近期聊天记录 ===\n{transcript}\n\n"
        f"请输出精炼更新后的完整 Markdown："
    )
    provider = agent.get("provider", "mock")
    combined = f"{sys_prompt}\n\n{user_prompt}"

    if provider == "openai_compat":
        raw = await asyncio.to_thread(_call_openai_compat_sync, agent, sys_prompt, user_prompt, 50.0)
    elif provider == "codex_cli":
        raw = await _run_codex_cli(agent, combined)
    elif provider == "hermes_cli":
        raw = await _run_hermes_cli(agent, combined)
    elif provider == "claude_cli":
        raw = await _run_claude_cli(agent, combined)
    elif provider == "custom_cli":
        raw = await _run_custom_cli(agent, combined)
    else:
        raise RuntimeError(f"Unsupported provider: {provider}")

    raw = re.sub(r"^```(?:markdown|md)?\s*\n?", "", raw.strip(), flags=re.IGNORECASE)
    raw = re.sub(r"\n?```\s*$", "", raw.strip())
    return raw.strip() + "\n"
