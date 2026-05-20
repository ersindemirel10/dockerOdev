FROM python:3.11-slim

WORKDIR /app

# Bağımlılıkları yükle
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Consumer kodlarını kopyala
COPY consumer/ /app/

# Producer ve test kodlarını kopyala (stres testi için)
COPY producer/ /app/producer/
COPY tests/ /app/tests/

# PYTHONPATH: producer modülünün tests/stress_test.py'den import edilebilmesi için
ENV PYTHONPATH=/app

# Ortam değişkenleri
ENV LOG_DIR=/shared/logs
ENV QUEUE_FILE=/shared/logs/log_queue.txt
ENV OUTPUT_DIR=/shared/logs/output
ENV PYTHONUNBUFFERED=1

# Dizinleri oluştur
RUN mkdir -p /shared/logs/output/sys_admin /shared/logs/output/dev /shared/logs/output/guvenlik /shared/logs/output/metrics

# Entrypoint
CMD ["python", "log_processor.py"]
