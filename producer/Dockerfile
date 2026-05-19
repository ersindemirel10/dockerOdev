FROM python:3.11-slim

WORKDIR /app

# Bağımlılıkları yükle (proje kökündeki requirements.txt'yi kopyala)
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Producer kodlarını kopyala
COPY producer/ /app/

# Ortam değişkenleri
ENV LOG_DIR=/shared/logs
ENV LOG_FILE=raw_logs.jsonl
ENV PYTHONUNBUFFERED=1

# Log dizinini oluştur (runtime'da da yapılıyor ama build'de de olsun)
RUN mkdir -p /shared/logs

# Entrypoint
CMD ["python", "log_producer.py"]
