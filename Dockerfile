FROM python:3.12-slim

# Set environment for Railway / container
ENV GROK_HOME=/root/.grok
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create .grok dir for state (will be persisted via Volume)
RUN mkdir -p /root/.grok/weather

# Run the weather monitor in loop mode
CMD ["python", "-u", "weather/weather_monitor.py", "--loop"]