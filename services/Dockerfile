# One Dockerfile for all four services. Pick the service with --build-arg SERVICE=...
#   docker build -t grocery-user-service --build-arg SERVICE=user-service ./services
FROM python:3.12-slim
ARG SERVICE
WORKDIR /app

# Dependencies first, so this layer is cached until they change
COPY common/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Shared code, then this service's own files (app.py, schema.sql) next to it
COPY common ./common
COPY ${SERVICE}/ .

RUN adduser --system --uid 1001 appuser
# A NUMERIC user: the container runtime does not have to look the name up in /etc/passwd
USER 1001

EXPOSE 8000
ENV PYTHONUNBUFFERED=1

# ONE worker process (with threads): the RabbitMQ consumer and the outbox publisher
# run as background threads inside it, so more workers would mean duplicate consumers.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "8", "--timeout", "120", "app:app"]