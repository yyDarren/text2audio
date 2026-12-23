FROM python:3.10-slim-bookworm
WORKDIR /build
COPY requirements-linux.txt ./
COPY wheels/ ./wheels/
RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --no-cache-dir --no-index --find-links=./wheels -r requirements-linux.txt
