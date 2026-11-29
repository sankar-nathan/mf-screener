# Frozen build environment: if a future Python or library release breaks something,
# this image still runs exactly what worked. Usage:
#   docker build -t mf-screener .
#   docker run --rm -v "$PWD/store:/app/store" -v "$PWD/site:/app/site" mf-screener
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY mfpipe mfpipe
COPY config config
CMD ["python", "-m", "mfpipe", "run", "--store", "store", "--site", "site", "--mode", "auto"]
