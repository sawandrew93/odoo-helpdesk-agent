# syntax=docker/dockerfile:1
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ ./app/
COPY scripts/ ./scripts/
COPY run_app.py ./

# Add scripts to Python path for kb_llm imports
ENV PYTHONPATH=/app:/app/scripts

# Expose port
EXPOSE 8000

# Run the application
CMD ["python", "run_app.py"]