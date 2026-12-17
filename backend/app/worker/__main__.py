"""Run with python -m app.worker from the backend directory."""

import argparse
import asyncio
import logging

from app.worker.runner import run_forever, run_once


def main() -> None:
    parser = argparse.ArgumentParser(description="Process due Internet Watchdog checks")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    args = parser.parse_args()
    from app.database import engine

    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(run_once(engine) if args.once else run_forever(engine))
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
