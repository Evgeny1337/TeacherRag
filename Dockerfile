FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .

# gcc нужен для сборки tree-sitter; torch — только CPU, без CUDA
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    gcc \
    g++ \
    build-essential \
 && pip install --no-cache-dir torch==2.15.0 \
    --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt \
 && apt-get purge -y --auto-remove gcc g++ build-essential \
 && rm -rf /var/lib/apt/lists/*

COPY . .

EXPOSE 8000

CMD ["gunicorn", "teacherrag.asgi:application", "-k", "uvicorn.workers.UvicornWorker", "-b", "0.0.0.0:8000"]
