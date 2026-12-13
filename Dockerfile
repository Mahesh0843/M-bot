FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/app/data MONITOR_PORT=9090 LOG_FORMAT=json
RUN useradd --create-home --uid 1000 botuser \
    && mkdir -p /app/data && chown botuser:botuser /app/data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY providers ./providers
COPY handlers ./handlers
USER botuser
VOLUME ["/app/data"]
EXPOSE 8080 9090
# Liveness: the monitoring server answers from the bot's own event loop.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"MONITOR_PORT\",\"9090\")}/healthz', timeout=4)" || exit 1
CMD ["python", "bot.py"]
