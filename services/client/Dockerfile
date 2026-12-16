# build context = repo root:  docker build -f services/client/Dockerfile .
FROM python:3.13-slim
WORKDIR /app
ENV APP_ROOT=/app PYTHONUNBUFFERED=1
COPY services/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY gen/ /app/gen/
COPY services/client/ /app/services/client/
EXPOSE 8000
CMD ["python", "services/client/bff.py"]
