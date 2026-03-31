import argparse
import os
import sys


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


class Config:
    def __init__(self):
        self.args = setup_args()
        self.token = self.args.token or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        if not self.token:
            print("错误: 未找到 TELEGRAM_BOT_TOKEN。请通过 --token 参数或环境变量设置。")
            sys.exit(1)

        self.ai_coding_cli = self.args.codingcli or os.getenv("AI_CODING_CLI", "opencode")
        self.project_workdir = self.args.workdir or os.getenv("PROJECT_WORKDIR", os.getcwd())
        self.cli_timeout_sec = 900
        self.proxy_override = self.args.proxy or os.getenv("TG_PROXY")
        self.allowed_chat_ids = self._parse_chat_ids()

    def _parse_chat_ids(self):
        raw = self.args.chatid or os.getenv("ALLOWED_CHAT_IDS", "").strip()
        if not raw:
            return set()
        return {int(part.strip()) for part in raw.split(",") if part.strip()}
