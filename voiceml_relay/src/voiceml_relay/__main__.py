"""Command-line entry point: run the relay until it is asked to stop."""

from __future__ import annotations

import asyncio
import signal
import sys

from .config import ConfigError, load, log, setup_logging
from .odoo import Odoo
from .server import Relay


def main() -> int:
    try:
        config = load()
    except ConfigError as exc:
        print(f"voiceml-relay: {exc}", file=sys.stderr)
        return 2
    setup_logging()

    async def run() -> None:
        odoo = Odoo(config)
        loop = asyncio.get_running_loop()
        stop: asyncio.Future[None] = loop.create_future()

        def halt() -> None:
            if not stop.done():
                stop.set_result(None)

        for number in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(number, halt)
        try:
            # leaving the block closes every socket, so each session still
            # delivers its transcript before the process exits
            async with await Relay(config, odoo).serve():
                log("listening", bind=config.bind, max_sessions=config.max_sessions)
                await stop
        finally:
            await odoo.aclose()

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
