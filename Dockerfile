FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# UI is main process (listens on PORT); monitor runs in background thread
ENV VESU_CONFIG=/config/config.yaml
CMD ["python", "start.py"]
