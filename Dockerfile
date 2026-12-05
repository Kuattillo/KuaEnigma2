FROM python:3.12-slim

# ffmpeg convierte los canales SD (MPEG-2) y las grabaciones a H.264/AAC.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . .

ENV PYTHONUNBUFFERED=1 \
    TZ=Europe/Madrid \
    KUA_DATA_DIR=/data

VOLUME /data
EXPOSE 8789

HEALTHCHECK --interval=30s --timeout=8s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8789/api/version',timeout=5)"

CMD ["python", "-m", "kuaenigma2", "--lan", "--port", "8789"]
