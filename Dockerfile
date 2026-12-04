# Use a lightweight Python base image
FROM python:3.12-slim

# Application configuration
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

# Set working directory
WORKDIR /app

# Create a non-root user
RUN groupadd --system appgroup && \
    useradd --system --gid appgroup --uid 10001 appuser

# Copy application files with correct ownership
COPY --chown=appuser:appgroup devops-task-board/ /app/

# Application listens on port 8080
EXPOSE 8080

# Run as a non-root user
USER appuser

# Start the application
CMD ["python", "app.py"]
