import asyncio
import time
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

class MessageStreamer:
    def __init__(self, update: Update):
        self.update = update
        self.message = None
        self.full_content = ""
        self.last_update_time = 0
        self.update_interval = 0.8
        self.max_len = 4000

    async def _send_or_edit(self, text: str, finalize: bool = False):
        if not text.strip() and not finalize:
            return
        display_text = text
        if finalize:
            display_text += " ●"
        try:
            if not self.message:
                self.message = await self.update.message.reply_text(display_text)
                self.last_update_time = time.time()
            else:
                now = time.time()
                if finalize or (now - self.last_update_time > self.update_interval):
                    await self.message.edit_text(display_text)
                    self.last_update_time = now
        except Exception as e:
            if "Message is not modified" not in str(e):
                print(f"Telegram 更新失败: {e}")

    async def add_chunk(self, chunk: str):
        self.full_content += chunk
        if len(self.full_content) > self.max_len:
            await self._send_or_edit(self.full_content, finalize=True)
            self.message = None
            self.full_content = ""
        else:
            await self._send_or_edit(self.full_content)

    async def finalize(self):
        await self._send_or_edit(self.full_content, finalize=True)


class TelegramBridgeBot:
    def __init__(self, config, executor):
        self.config = config
        self.executor = executor
        self.sessions = {}
        self.locks = {}

    def is_chat_allowed(self, chat_id: int):
        if not self.config.allowed_chat_ids:
            return True
        return chat_id in self.config.allowed_chat_ids

    async def start_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message: return
        if not self.is_chat_allowed(update.effective_chat.id):
            await update.message.reply_text("未授权")
            return
        await update.message.reply_text("AI Coding 桥接器已就绪。")

    async def reset_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message: return
        chat_id = update.effective_chat.id
        if not self.is_chat_allowed(chat_id): return
        self.sessions.pop(chat_id, None)
        await update.message.reply_text("会话已重置。")

    async def status_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message: return
        chat_id = update.effective_chat.id
        if not self.is_chat_allowed(chat_id): return
        session = self.sessions.get(chat_id, "(无)")
        await update.message.reply_text(f"id: {chat_id}\nsession: {session}\ncli: {self.config.ai_coding_cli}")

    async def relay_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text: return
        chat_id = update.effective_chat.id
        if not self.is_chat_allowed(chat_id): return

        # 每个 chat 拥有独立的处理锁
        lock = self.locks.setdefault(chat_id, asyncio.Lock())
        if lock.locked():
            await update.message.reply_text("正在处理中，请稍后...")
            return

        async with lock:
            # 1. 立即展示“正在输入”状态
            await context.bot.send_chat_action(chat_id=chat_id, action="typing")

            streamer = MessageStreamer(update)
            # 2. 先发送占位符 "..."
            await streamer.add_chunk("...")

            session_id = self.sessions.get(chat_id)

            # 3. 循环读取流，直到生成器彻底耗尽
            try:
                async for chunk, new_sid in self.executor.run_gen(update.message.text, session_id):
                    # 无论是否有文本内容，只要有 sessionID 就立刻存入 Bot
                    if new_sid:
                        self.sessions[chat_id] = new_sid

                    # 处理内容块
                    if chunk:
                        # AI 真正开口时（无论是思考、说话还是工具调用），清除初始占位符
                        if streamer.full_content == "...":
                            streamer.full_content = ""
                        await streamer.add_chunk(chunk)
            except Exception as e:
                print(f"流式读取异常: {e}")
                await streamer.add_chunk(f"\n[执行异常: {e}]")
            finally:
                # 只有当整个 run_gen 任务彻底结束（子进程退出），才打上结束标志
                await streamer.finalize()


    def run(self, request_kwargs):
        app = (
            ApplicationBuilder()
            .token(self.config.token)
            .request(HTTPXRequest(**request_kwargs))
            .get_updates_request(HTTPXRequest(**request_kwargs))
            .build()
        )
        app.add_handler(CommandHandler("start", self.start_handler))
        app.add_handler(CommandHandler("reset", self.reset_handler))
        app.add_handler(CommandHandler("status", self.status_handler))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.relay_handler))
        app.run_polling()
