FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
EXPOSE 18800
ENV PORT=18800
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "18800"]
