"""Runs the server: `python -m backend.serve`. HOST, PORT and WEB_DIR come from the environment."""

import logging
import os
import socket
import threading
import webbrowser
from typing import Any

import uvicorn

from backend.config import get_config


class Server(uvicorn.Server):
    async def shutdown(self, *args: Any, **kwargs: Any) -> None:
        await super().shutdown(*args, **kwargs)
        # Everything is closed now. Python would still wait for threads in which yt-dlp hangs on
        # a slow answer, and their unfinished files are of no use.
        logging.shutdown()
        os._exit(0)


def lan_address() -> str | None:
    """The address of this machine in its network. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except OSError:
            return None
        return probe.getsockname()[0]


def main() -> None:
    config = get_config()
    if config.web_dir:
        local = f"http://localhost:{config.port}"
        print(f"\nDulidan Music: {local}  (stop with Ctrl+C)")
        if config.host == "0.0.0.0" and (address := lan_address()):
            print(f"In your network: http://{address}:{config.port}\n", flush=True)
        if os.environ.get("OPEN_BROWSER"):
            opener = threading.Timer(2, webbrowser.open, [local])
            opener.daemon = True
            opener.start()
    # Access logs stay off because stream URLs can carry a token.
    Server(
        uvicorn.Config(
            "backend.main:app",
            host=config.host,
            port=config.port,
            access_log=False,
            timeout_graceful_shutdown=2,
        )
    ).run()


if __name__ == "__main__":
    main()
