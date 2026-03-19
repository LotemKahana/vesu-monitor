"""
Launcher: run the config UI (Flask) as the main process.
Monitoring is triggered via POST /trigger, called by Cloud Scheduler.
"""

import logging
import os

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

if __name__ == "__main__":
    from config_ui import app

    host = os.environ.get("FLASK_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    logger.info("Starting UI on %s:%s", host, port)
    app.run(host=host, port=port, debug=False)
