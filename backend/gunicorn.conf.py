"""gunicorn settings for production (Render): gunicorn config.wsgi -c gunicorn.conf.py"""

import os

# Render passes the port to listen on in $PORT.
bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"

# 2 processes x 4 threads. Requests mostly wait on Mapbox and Open-Meteo, so threads
# keep several plans in flight without the memory of more processes.
workers = 2
worker_class = "gthread"
threads = 4

# A plan can take about 15 s on a cold start (geocoding, routing, cold weather fetch).
timeout = 60
graceful_timeout = 30

accesslog = "-"
errorlog = "-"
