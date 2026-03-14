FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Default: run monitor (config path overridden by compose or run)
ENV VESU_CONFIG=/config/config.yaml
CMD ["python", "monitor.py", "-c", "/config/config.yaml"]
