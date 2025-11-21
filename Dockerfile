FROM python:3.12-slim

WORKDIR /app
COPY app.py requirements.txt templates/index.html ./
COPY templates ./templates

RUN pip install --no-cache-dir -r requirements.txt

CMD ["python", "app.py"]