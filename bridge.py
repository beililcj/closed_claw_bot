import argparse
import asyncio
import json
import os
import socket
import sys
import time
from urllib.parse import urlparse

import httpx
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters
from telegram.request import HTTPXRequest


def setup_args():
    parser = argparse.ArgumentParser(
        description="Telegram <-> AI Coding CLI (OpenCode/Claude-Code) 消息桥接器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
环境变量优先级 (高于默认值，低于命令行参数):
  TELEGRAM_BOT_TOKEN: 必填，从 BotFather 获取。
  AI_CODING_CLI: 可选，默认 'opencode'。
  PROJECT_WORKDIR: 可选，默认当前目录。
  ALLOWED_CHAT_IDS: 可选，逗号分隔，如 '123,456'。
  TG_PROXY: 可选，强制指定代理地址。
        """,
    )
    parser.add_argument("-to", "--token", help="Telegram Bot Token (也可通过 TELEGRAM_BOT_TOKEN 设置)")
    parser.add_argument("-cc", "--codingcli", help="AI Coding CLI 名称/路径 (默认: opencode)")
    parser.add_argument("-wd", "--workdir", help="项目工作目录 (默认: 当前目录)")
    parser.add_argument("-pr", "--proxy", help="手动指定代理 (如: socks5://127.0.0.1:7897)")
    parser.add_argument("-ci", "--chatid", help="允许的 Chat ID 列表，逗号分隔 (如: 1234,5678)")

    return parser.parse_args()


# --- 配置加载 ---
args = setup_args()

TOKEN = args.token or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
if not TOKEN:
    print("错误: 未找到 TELEGRAM_BOT_TOKEN。请通过 --token 参数或环境变量设置。")
    print("使用 --help 查看详细帮助。")
    sys.exit(1)

AI_CODING_CLI = args.codingcli or os.getenv("AI_CODING_CLI", "opencode")
PROJECT_WORKDIR = args.workdir or os.getenv("PROJECT_WORKDIR", os.getcwd())
CLI_TIMEOUT_SEC = 900
TG_PROXY_OVERRIDE = args.proxy or os.getenv("TG_PROXY")


def parse_allowed_chat_ids(raw_ids_str: str | None):
    raw = raw_ids_str or os.getenv("ALLOWED_CHAT_IDS", "").strip()
    if not raw:
        return set()
    return {int(part.strip()) for part in raw.split(",") if part.strip()}


ALLOWED_CHAT_IDS = parse_allowed_chat_ids(args.chatid)

# --- 内部状态 ---
CHAT_SESSIONS = {}
CHAT_LOCKS = {}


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
    if TG_PROXY_OVERRIDE:
        proxy = normalize_proxy(TG_PROXY_OVERRIDE)
        if proxy:
            yield proxy, "manual/env:TG_PROXY"
            return

    seen = set()
    env_keys = ["ALL_PROXY", "all_proxy", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"]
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


class MessageStreamer:
    """管理 Telegram 消息的流式更新"""

    def __init__(self, update: Update):
        self.update = update
        self.message = None
        self.full_content = ""
        self.last_update_time = 0
        self.update_interval = 0.8  # 秒，防止频率限制
        self.max_len = 4000  # Telegram 上限 4096

    async def _send_or_edit(self, text: str, finalize: bool = False):
        if not text.strip() and not finalize:
            return

        display_text = text
        if finalize:
            display_text += " ●"  # 结束标志

        try:
            if not self.message:
                self.message = await self.update.message.reply_text(display_text)
                self.last_update_time = time.time()
            else:
                now = time.time()
                # 只有距离上次更新超过间隔，或者最终完成时，才触发编辑
                if finalize or (now - self.last_update_time > self.update_interval):
                    await self.message.edit_text(display_text)
                    self.last_update_time = now
        except Exception as e:
            # 忽略频繁编辑导致的错误，或者内容未改变的错误
            if "Message is not modified" not in str(e):
                print(f"Telegram 更新失败: {e}")

    async def add_chunk(self, chunk: str):
        self.full_content += chunk
        # 如果当前消息太长，开启新消息
        if len(self.full_content) > self.max_len:
            await self._send_or_edit(self.full_content, finalize=True)
            self.message = None
            self.full_content = ""
        else:
            await self._send_or_edit(self.full_content)

    async def finalize(self, error_msg: str = None):
        if error_msg:
            self.full_content += f"\n\n[错误]: {error_msg}"
        await self._send_or_edit(self.full_content, finalize=True)


async def run_cli_gen(message: str, session_id: str | None):
    """异步生成器，实时产生 CLI 输出片段"""
    cmd = [AI_CODING_CLI, "run", "--format", "json", "--dir", PROJECT_WORKDIR]
    if session_id:
        cmd += ["--session", session_id]
    cmd.append(message)

    process = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    last_session_id = session_id
    try:
        while True:
            line = await process.stdout.readline()
            if not line:
                break

            line_str = line.decode("utf-8", errors="replace").strip()
            if not line_str:
                continue

            try:
                data = json.loads(line_str)
                # 更新 Session ID
                sid = data.get("sessionID")
                if sid:
                    last_session_id = sid

                # 提取文本或思考过程
                content = ""
                if data.get("type") in ("text", "thought"):
                    content = data.get("part", {}).get("text", "")
                
                if content:
                    yield content, last_session_id
            except json.JSONDecodeError:
                continue

        # 检查错误输出
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=5)
        if process.returncode != 0:
            stderr_text = stderr.decode("utf-8", errors="replace").strip()
            yield f"\n(CLI 异常退出, code={process.returncode})\n{stderr_text}", last_session_id

    except asyncio.TimeoutError:
        process.kill()
        yield "\n(执行超时)", last_session_id
    except Exception as e:
        yield f"\n(执行异常: {e})", last_session_id


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return
    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权 chat_id={chat_id}")
        return

    await update.message.reply_text("AI Coding 桥接器已就绪。请直接发送指令。")


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return
    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权 chat_id={chat_id}")
        return

    CHAT_SESSIONS.pop(chat_id, None)
    await update.message.reply_text("会话已重置。")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return
    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权 chat_id={chat_id}")
        return

    current_session = CHAT_SESSIONS.get(chat_id, "(无)")
    await update.message.reply_text(
        f"id: {chat_id}\n"
        f"session: {current_session}\n"
        f"cli: {AI_CODING_CLI}"
    )


async def relay_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return

    chat_id = update.effective_chat.id
    if not is_chat_allowed(chat_id):
        await update.message.reply_text(f"未授权")
        return

    text = (update.message.text or "").strip()
    if not text:
        return

    lock = CHAT_LOCKS.setdefault(chat_id, asyncio.Lock())
    if lock.locked():
        await update.message.reply_text("请等待当前任务完成。")
        return

    async with lock:
        streamer = MessageStreamer(update)
        session_id = CHAT_SESSIONS.get(chat_id)
        
        async for chunk, new_session_id in run_cli_gen(text, session_id):
            if new_session_id:
                CHAT_SESSIONS[chat_id] = new_session_id
            await streamer.add_chunk(chunk)
        
        await streamer.finalize()


# --- 启动逻辑 ---

PROXY_URL, PROXY_SOURCE, PROXY_DIAGNOSTICS = pick_proxy_url()
DIRECT_MODE = False

if not PROXY_URL:
    direct_ok, direct_detail = probe_direct_network()
    if direct_ok:
        DIRECT_MODE = True
        PROXY_SOURCE = f"direct ({direct_detail})"
    else:
        lines = ["未找到可用代理，且直连 Telegram 不可达。"]
        for proxy, source, ok, detail in PROXY_DIAGNOSTICS:
            stat = "OK" if ok else "FAIL"
            lines.append(f"- {stat} {proxy} ({source}) -> {detail}")
        print("\n".join(lines))
        sys.exit(1)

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

print(f"Bridge started with {PROXY_SOURCE}")
print(f"CLI: {AI_CODING_CLI} | Workdir: {PROJECT_WORKDIR}")

if __name__ == "__main__":
    app.run_polling()
