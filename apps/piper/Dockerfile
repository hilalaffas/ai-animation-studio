FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir "piper-tts[http]==1.4.2"

WORKDIR /data
EXPOSE 5000
