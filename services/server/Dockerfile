# build context = repo root:  docker build -f services/server/Dockerfile .
FROM python:3.13-slim
WORKDIR /app
ENV APP_ROOT=/app PYTHONUNBUFFERED=1
COPY services/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY gen/ /app/gen/
COPY app/ /app/app/
COPY services/server/ /app/services/server/
EXPOSE 50052
CMD ["python", "services/server/server.py"]
