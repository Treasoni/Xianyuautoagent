FROM node:24-bookworm-slim AS ui
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
RUN npm run build

FROM python:3.14-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 FISH_DATA=/var/lib/yuban
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 -m fish && mkdir -p /var/lib/yuban && chown fish /var/lib/yuban
COPY fish/ ./fish/
COPY launcher.py .
COPY --from=ui /web/dist ./web/dist
USER fish
EXPOSE 8765
HEALTHCHECK --interval=20s --timeout=4s --retries=3 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)"
CMD ["python","launcher.py","--no-browser","--host","0.0.0.0"]
