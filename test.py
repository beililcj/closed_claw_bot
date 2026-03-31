import asyncio
import json
import os
import socket
from urllib.parse import urlparse

import httpx
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters
from telegram.request import HTTPXRequest

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
if not TOKEN:
    raise RuntimeError("请先设置环境变量 TELEGRAM_BOT_TOKEN")

OPENCODE_BIN = os.getenv("OPENCODE_BIN", "opencode")
OPENCODE_WORKDIR = os.getenv("OPENCODE_WORKDIR", os.getcwd())
OPENCODE_TIMEOUT_SEC = int(os.getenv("OPENCODE_TIMEOUT_SEC", "900"))

CHAT_SESSIONS = {}
CHAT_LOCKS = {}


def parse_allowed_chat_ids():
    values = []
    single = os.getenv("ALLOWED_CHAT_ID", "").strip()
    if single:
        values.append(single)
    multiple = os.getenv("ALLOWED_CHAT_IDS", "").strip()
    if multiple:
        values.extend(part.strip() for part in multiple.split(","))

    allowed = set()
    for value in values:
        if value:
            allowed.add(int(value))
    return allowed


ALLOWED_CHAT_IDS = parse_allowed_chat_ids()


def normalize_proxy(raw: str):
    value = raw.strip().strip('"').strip("'")
    if not value:
        return None
    if value.startswith("socks://"):
        return "socks5://" + value[len("socks://") :]
    if "://" in value:
        return value
    return f"socks5://{value}"


def iter_proxy_candidates():
    seen = set()
    env_keys = [
        "TG_PROXY",
        "ALL_PROXY",
        "all_proxy",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "https_proxy",
        "http_proxy",
    ]

    for key in env_keys:
        raw = os.getenv(key)
        if not raw:
            continue
        proxy = normalize_proxy(raw)
        if proxy and proxy not in seen:
            seen.add(proxy)
            yield proxy, f"env:{key}"

    common_ports = [7897, 7891, 7890, 10808, 1080]
    for port in common_ports:
        for scheme in ("socks5", "http"):
            proxy = f"{scheme}://127.0.0.1:{port}"
            if proxy in seen:
                continue
            seen.add(proxy)
            yield proxy, f"auto:{scheme}:127.0.0.1:{port}"


def probe_proxy(url: str):
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    if port is None:
        return False, "missing port"

    try:
        with socket.create_connection((host, port), timeout=2):
            pass
    except OSError as exc:
        return False, f"port unreachable: {exc}"

    try:
        with httpx.Client(
            proxy=url,
            trust_env=False,
            timeout=httpx.Timeout(connect=8, read=8, write=8, pool=8),
            follow_redirects=True,
        ) as client:
            response = client.get("https://api.telegram.org")
        return True, f"telegram reachable: HTTP {response.status_code}"
    except Exception as exc:
        return False, f"telegram probe failed: {type(exc).__name__}: {exc}"


def probe_direct_network():
    try:
        with httpx.Client(
            trust_env=False,
            timeout=httpx.Timeout(connect=8, read=8, write=8, pool=8),
            follow_redirects=True,
        ) as client:
            response = client.get("https://api.telegram.org")
        return True, f"telegram reachable directly: HTTP {response.status_code}"
    except Exception as exc:
        return False, f"direct probe failed: {type(exc).__name__}: {exc}"


def pick_proxy_url():
    diagnostics = []
    for proxy, source in iter_proxy_candidates():
        ok, detail = probe_proxy(proxy)
        diagnostics.append((proxy, source, ok, detail))
        if ok:
            return proxy, source, diagnostics

    return None, None, diagnostics


def check_proxy(url: str):
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    if port is None:
        raise RuntimeError(f"代理地址缺少端口: {url}")
    with socket.create_connection((host, port), timeout=2):
        pass


def is_chat_allowed(chat_id: int):
    if not ALLOWED_CHAT_IDS:
        return True
    return chat_id in ALLOWED_CHAT_IDS


async def send_long_message(update: Update, text: str):
    if not update.message:
        return
    if not text:
        await update.message.reply_text("(OpenCode 没有返回文本内容)")
        return

    max_len = 3500
    for i in range(0, len(text), max_len):
        await update.message.reply_text(text[i : i + max_len])


def parse_opencode_output(stdout_text: str):
    session_id = None
    text_parts = []

    for line in stdout_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue

        session_id = data.get("sessionID") or session_id
        if data.get("type") != "text":
            continue
        part = data.get("part") or {}
        text = part.get("text")
        if text:
            text_parts.append(text)

    return "\n".join(text_parts).strip(), session_id


def tail_text(text: str, limit: int = 40):
    lines = text.splitlines()
    if len(lines) <= limit:
        return text
    return "\n".join(lines[-limit:])


async def run_opencode(message: str, session_id: str | None):
    cmd = [
        OPENCODE_BIN,
        "run",
        "--format",
        "json",
        "--dir",
        OPENCODE_WORKDIR,
    ]
    if session_id:
        cmd += ["--session", session_id]
    cmd.append(message)

    process = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=OPENCODE_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        process.kill()
        await process.communicate()
        return False, f"OpenCode 执行超时（>{OPENCODE_TIMEOUT_SEC}s）", session_id

    stdout_text = stdout.decode("utf-8", errors="replace")
    stderr_text = stderr.decode("utf-8", errors="replace")
    answer, new_session_id = parse_opencode_output(stdout_text)
    final_session_id = new_session_id or session_id

    if process.returncode != 0:
        error_tail = tail_text(stderr_text.strip() or stdout_text.strip())
        return False, f"OpenCode 执行失败（exit={process.returncode}）\n\n{error_tail}", final_session_id

    if not answer:
        answer = "(OpenCode 已执行，但未返回可解析文本)"

    return True, answer, final_session_id


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return
    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权 chat_id={chat_id}")
        return

    await update.message.reply_text(
        "中转器已启动。\n"
        "直接发送文本，我会转发给 OpenCode 并回传结果。\n"
        "可用命令：/start /reset /status"
    )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return
    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权 chat_id={chat_id}")
        return

    CHAT_SESSIONS.pop(chat_id, None)
    await update.message.reply_text("会话已重置。下一条消息将开始新会话。")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return
    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权 chat_id={chat_id}")
        return

    current_session = CHAT_SESSIONS.get(chat_id, "(无)")
    await update.message.reply_text(
        f"chat_id={chat_id}\n"
        f"session={current_session}\n"
        f"workdir={OPENCODE_WORKDIR}\n"
        f"opencode={OPENCODE_BIN}"
    )


async def relay_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return

    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权 chat_id={chat_id}")
        return

    text = (update.message.text or "").strip()
    if not text:
        return

    lock = CHAT_LOCKS.setdefault(chat_id, asyncio.Lock())
    if lock.locked():
        await update.message.reply_text("上一条消息还在处理中，请稍后再发。")
        return

    async with lock:
        await update.message.reply_text("收到，正在转发给 OpenCode...")
        session_id = CHAT_SESSIONS.get(chat_id)
        ok, output, new_session_id = await run_opencode(text, session_id)
        if new_session_id:
            CHAT_SESSIONS[chat_id] = new_session_id

        await send_long_message(update, output)


PROXY_URL, PROXY_SOURCE, PROXY_DIAGNOSTICS = pick_proxy_url()
DIRECT_MODE = False

if not PROXY_URL:
    direct_ok, direct_detail = probe_direct_network()
    if direct_ok:
        DIRECT_MODE = True
        PROXY_SOURCE = f"direct ({direct_detail})"
    else:
        lines = [
            "未找到可用代理，且直连 Telegram 不可达。",
            "可设置 TG_PROXY 强制指定，例如: TG_PROXY=socks5://127.0.0.1:7897",
            "代理探测结果:",
        ]
        for proxy, source, ok, detail in PROXY_DIAGNOSTICS:
            status = "OK" if ok else "FAIL"
            lines.append(f"- {status} {proxy} ({source}) -> {detail}")
        lines.append(f"- FAIL direct -> {direct_detail}")
        raise RuntimeError("\n".join(lines))

request_kwargs = {
    "httpx_kwargs": {"trust_env": False},
    "connect_timeout": 20,
    "read_timeout": 20,
    "write_timeout": 20,
    "pool_timeout": 20,
}
if not DIRECT_MODE:
    check_proxy(PROXY_URL)
    request_kwargs["proxy"] = PROXY_URL

request = HTTPXRequest(**request_kwargs)
get_updates_request = HTTPXRequest(**request_kwargs)
app = (
    ApplicationBuilder()
    .token(TOKEN)
    .request(request)
    .get_updates_request(get_updates_request)
    .build()
)
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("reset", reset))
app.add_handler(CommandHandler("status", status))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, relay_text))

if DIRECT_MODE:
    print(f"Bridge is starting without proxy ({PROXY_SOURCE})")
else:
    print(f"Bridge is starting with proxy: {PROXY_URL} ({PROXY_SOURCE})")
print(f"OpenCode bin: {OPENCODE_BIN}")
print(f"OpenCode workdir: {OPENCODE_WORKDIR}")
if ALLOWED_CHAT_IDS:
    print(f"Allowed chat ids: {sorted(ALLOWED_CHAT_IDS)}")
else:
    print("Allowed chat ids: all (未设置 ALLOWED_CHAT_ID/ALLOWED_CHAT_IDS)")

app.run_polling()
