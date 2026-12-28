"""Send a test alert: `docker compose exec api python -m src.alerts`."""

import logging
import sys

from src.alerts.service import start_alerts

if __name__ == "__main__":
    logging.basicConfig()
    if not start_alerts("test", remember=False):
        sys.exit("ALERT_CHAT_ID is not set, so alerts are off.")
    logging.error("Test alert")
