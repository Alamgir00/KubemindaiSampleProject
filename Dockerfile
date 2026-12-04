# Lightweight Python base image
FROM python:3.12-slim

# Update OS packages to available patched versions
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Application configuration
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

# Create non-root user
RUN groupadd --system appgroup && \
    useradd --system --gid appgroup --uid 10001 appuser

# Copy application
COPY --chown=appuser:appgroup devops-task-board/ /app/

EXPOSE 8080

USER appuser

CMD ["python", "app.py"]
