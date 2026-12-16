# build context = repo root:  docker build -f services/waap/Dockerfile .
FROM python:3.13-slim
WORKDIR /app
ENV APP_ROOT=/app PYTHONUNBUFFERED=1
COPY services/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY gen/ /app/gen/
COPY tools/ /app/tools/
COPY services/waap/ /app/services/waap/
EXPOSE 50051 8090
CMD ["python", "services/waap/inspector.py"]
