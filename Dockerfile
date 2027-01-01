FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data PORT=8080 LISTEN_HOST=0.0.0.0
WORKDIR /app
RUN groupadd --gid 10001 puck-ledger && useradd --uid 10001 --gid 10001 --no-create-home puck-ledger && mkdir /data && chown 10001:10001 /data
COPY app.py ./
COPY static ./static
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s CMD ["python","-c","import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8080') + '/health', timeout=2).close()"]
CMD ["python","app.py"]
