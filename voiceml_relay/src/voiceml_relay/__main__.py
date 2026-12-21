"""Command-line entry point: run the relay until it is asked to stop."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from .config import ConfigError, load, log, setup_logging
from .odoo import Odoo
from .server import Relay
from .session import CLIENT_CLOSE_SECONDS

SHUTDOWN_SECONDS = 100.0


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

        async def serve() -> None:
            async with await Relay(config, odoo).serve():
                log("listening", bind=config.bind, max_sessions=config.max_sessions)
                await stop

        try:
            serving = asyncio.create_task(serve())
            done, _ = await asyncio.wait(
                {stop, serving}, return_when=asyncio.FIRST_COMPLETED
            )
            if serving in done:
                serving.result()
                return
            try:
                await asyncio.wait_for(serving, SHUTDOWN_SECONDS)
            except asyncio.TimeoutError:
                log("shutdown_timeout", logging.ERROR)
        finally:
            try:
                await asyncio.wait_for(odoo.aclose(), CLIENT_CLOSE_SECONDS)
            except asyncio.TimeoutError:
                log("odoo_close_timeout", logging.WARNING)

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
