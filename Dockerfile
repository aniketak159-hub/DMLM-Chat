FROM python:3.10-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project files
COPY . .

# Expose port 7860 (Hugging Face standard)
EXPOSE 7860

# Set environment variable for port
ENV PORT=7860

# Run the server
CMD ["python", "kira_server.py"]
