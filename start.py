"""
Launcher: run the monitor in a background thread and the config UI (Flask) as the main process.
Used for Cloud Run / Docker so the container has an HTTP server (UI) while monitoring runs continuously.
"""

import os
import sys
import threading


def run_monitor() -> None:
    """Run the periodic monitor in this thread (infinite loop)."""
    config_path = os.environ.get("VESU_CONFIG", "/config/config.yaml")
    sys.argv = ["monitor.py", "-c", config_path]
    from monitor import main

    main()


if __name__ == "__main__":
    monitor_thread = threading.Thread(target=run_monitor, daemon=False)
    monitor_thread.start()

    from config_ui import app

    host = os.environ.get("FLASK_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port, debug=False)
