"""`python -m offerkavach.worker`: run the job loop until SIGTERM or SIGINT."""

from __future__ import annotations

import logging

from offerkavach.queue.factory import get_queue
from offerkavach.worker.loop import Worker, install_signal_handlers


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    worker = Worker(get_queue())
    install_signal_handlers(worker)
    worker.run_forever()


if __name__ == "__main__":
    main()
