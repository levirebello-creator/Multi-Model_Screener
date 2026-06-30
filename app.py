"""
app.py — Thin entry-point shim.

The application's real implementation now lives in main.py (per the
modular project structure: database.py, universe.py, downloader.py,
cache.py, indicators.py, ranking.py, scanner.py, portfolio.py, utils.py,
main.py). This file exists only so that any existing deployment pointed
at "app.py" keeps working without reconfiguration — point Streamlit Cloud
at either app.py or main.py; both launch the same application.
"""

from main import main

if __name__ == "__main__":
    main()
