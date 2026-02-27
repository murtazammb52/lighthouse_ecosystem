FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY watcher/ ./watcher/
EXPOSE 3000
CMD ["uvicorn", "watcher.main:app", "--host", "0.0.0.0", "--port", "3000"]
