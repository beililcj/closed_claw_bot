# TGBridge: Telegram <-> AI Coding CLI 消息桥接器

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

**TGBridge** 是一个轻量级的消息桥接工具，它允许开发者通过手机 Telegram 发送指令，远程调用服务器上的 AI Coding CLI 工具（如 OpenCode, Claude Code 等），并实时获得流式回复。

---

## 🚀 核心特性

- **流式实时回复**：采用异步生成器与打字机效果，在 Telegram 手机端实时展示 AI 的思考与回复过程。
- **工业级架构**：模块化解耦设计，支持 CLI 调用、代理自动探测、多会话并发控制。
- **现代化分发**：支持标准的 Python 包运行模式，并预置了 `pyproject.toml` 打包规范。
- **自适应网络**：内置多级代理探测逻辑（SOCKS5/HTTP），确保在各种网络环境下稳定连接 Telegram API。
- **安全隔离**：支持 Chat ID 白名单过滤，确保只有授权用户能操作服务器。

---

## 📦 快速开始

### 1. 环境准备
确保您的系统已安装 Python 3.10+，并具备 `opencode` 或类似的 AI CLI 工具。

```bash
# 克隆仓库
git clone https://github.com/your-repo/closed-claw_bot.git
cd closed_claw_bot

# 安装依赖
pip install .
```

### 2. 启动服务

您可以直接使用 `tgbridge` 命令启动（安装模式），或通过 Python 模块方式运行（开发者模式）。

#### 方式 A：标准启动 (推荐)
```bash
tgbridge -to "<your-bot-token>" -wd "/path/to/project" -ci "123456"
```

#### 方式 B：模块运行 (无需安装)
```bash
python3 -m tgbridge -to "<your-bot-token>" -wd "/path/to/project"
```

---

## 🛠 命令行参数

使用 `tgbridge --help` 查看完整参数说明：

| 短参数 | 长参数 | 描述 | 默认值 |
| :--- | :--- | :--- | :--- |
| `-to` | `--token` | Telegram Bot Token | (必填) |
| `-cc` | `--codingcli` | AI CLI 命令名/路径 | `opencode` |
| `-wd` | `--workdir` | 项目工作目录 | `os.getcwd()` |
| `-ci` | `--chatid` | 允许访问的 Chat ID 列表 | (全部允许) |
| `-pr` | `--proxy` | 手动指定代理地址 | (自动探测) |

---

## 💬 交互命令

- `/start`：验证连接并显示欢迎信息。
- `/status`：查看当前 Session ID、工作目录及 CLI 状态。
- `/reset`：重置当前会话，开启全新对话上下文。
- **普通文本**：直接转发给后端 AI CLI 执行。

---

## 📂 项目结构

```text
.
├── tgbridge/          # 核心源代码包
│   ├── core/          # 执行器、Bot 逻辑、网络层
│   ├── utils/         # 配置与工具类
│   └── ui/            # (预留) TUI/GUI 界面层
├── pyproject.toml     # 现代 Python 编译打包定义
├── requirements.txt   # 依赖清单
└── bridge.py          # (已移除) 统一使用 python -m tgbridge 启动
```

---

## 📄 开源协议
本项目采用 [MIT License](LICENSE) 协议。
