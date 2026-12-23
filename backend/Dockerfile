FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DB_PATH=/data/lab_hardware.db

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt


COPY database.py app.py ./

# Mount point for Docker Named Volume (lab-hardware-data)
RUN mkdir -p /data

EXPOSE 5000

CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--threads", "4", "--timeout", "30", "app:app"]
