FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ytcal ./ytcal
ENV YTCAL_DATA=/data PYTHONUNBUFFERED=1
VOLUME /data
CMD ["python", "-m", "ytcal", "run"]
