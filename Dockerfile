FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/app/data
RUN useradd --create-home --uid 1000 botuser \
    && mkdir -p /app/data && chown botuser:botuser /app/data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY providers ./providers
COPY handlers ./handlers
USER botuser
VOLUME ["/app/data"]
EXPOSE 8080
CMD ["python", "bot.py"]
