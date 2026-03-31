import asyncio
import json
import os


class CLIExecutor:
    def __init__(self, cli_bin, workdir):
        self.cli_bin = cli_bin
        self.workdir = workdir

    async def run_gen(self, message: str, session_id: str | None):
        """通过双管道并发监听，实现包含工具结果的完整流式输出"""
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"

        # 确保消息被正确引用
        cmd = [self.cli_bin, "run", "--format", "json", "--dir", self.workdir]
        if session_id:
            cmd += ["--session", session_id]
        cmd.append(message)

        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env
        )

        last_session_id = session_id
        
        async def read_stdout():
            nonlocal last_session_id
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
                        sid = data.get("sessionID")
                        if sid:
                            last_session_id = sid

                        event_type = data.get("type")
                        content = ""
                        
                        if event_type in ("text", "thought"):
                            text = data.get("part", {}).get("text", "")
                            # 过滤掉 AI 对系统规则的机械确认（Meta-Noise）
                            if "segmented output" in text.lower() and "rules" in text.lower():
                                continue
                            content = text
                        elif event_type == "tool_use":
                            tool_name = data.get("name", "tool")
                            content = f"\n[🔍 正在调用 {tool_name}...]\n"
                        elif event_type == "tool_result":
                            # 核心修复：回显工具执行结果的缩略信息
                            result = data.get("result", "")
                            if isinstance(result, str):
                                # 截取前100个字符，避免手机端刷屏
                                summary = result[:100].replace("\n", " ")
                                content = f"\n[✅ 返回结果: {summary}...]\n"
                        
                        if content or sid:
                            yield content, last_session_id
                    except json.JSONDecodeError:
                        continue
            except Exception as e:
                yield f"\n(读取异常: {e})", last_session_id

        # 消耗 stderr 防止死锁
        async def read_stderr():
            try:
                while True:
                    if not await process.stderr.readline():
                        break
            except Exception:
                pass

        stderr_task = asyncio.create_task(read_stderr())
        
        async for chunk, sid in read_stdout():
            yield chunk, sid
            
        await process.wait()
        await stderr_task
