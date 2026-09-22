FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Install dependencies
RUN uv sync --frozen --no-dev

# Copy project files
COPY . .

# Persist the bot state (mounted as a volume in docker-compose.yaml)
RUN mkdir -p /app/data

# Sensor API (only used when sensor_api.enabled is true)
EXPOSE 8080

# Start the unified bot
CMD ["uv", "run", "python", "main.py", "run"]
