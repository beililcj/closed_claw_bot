import sys
from tgbridge.utils.config import Config
from tgbridge.core.network import ProxyManager, probe_direct_network
from tgbridge.core.executor import CLIExecutor
from tgbridge.core.bot import TelegramBridgeBot

def main():
    config = Config()
    proxy_manager = ProxyManager(config.proxy_override)
    executor = CLIExecutor(config.ai_coding_cli, config.project_workdir)
    bot = TelegramBridgeBot(config, executor)

    proxy_url, source, diagnostics = proxy_manager.pick_proxy()
    direct_mode = False

    if not proxy_url:
        direct_ok, detail = probe_direct_network()
        if direct_ok:
            direct_mode = True
            source = f"direct ({detail})"
        else:
            print("未找到可用代理且直连失败。探测详情:")
            for p, s, ok, d in diagnostics:
                print(f"- {'OK' if ok else 'FAIL'} {p} ({s}) -> {d}")
            sys.exit(1)

    request_kwargs = {
        "httpx_kwargs": {"trust_env": False},
        "connect_timeout": 20,
        "read_timeout": 20,
        "write_timeout": 20,
        "pool_timeout": 20,
    }
    if not direct_mode:
        request_kwargs["proxy"] = proxy_url

    print(f"Bridge started via {source}")
    print(f"CLI: {config.ai_coding_cli} | Workdir: {config.project_workdir}")
    
    bot.run(request_kwargs)

if __name__ == "__main__":
    main()
