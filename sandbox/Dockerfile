# docker build -t patchproof-sandbox:latest --build-context shop=shop sandbox
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-17 redis-server \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home sandbox

COPY --from=shop requirements.txt requirements-dev.txt /opt/shop/
COPY requirements.txt /opt/sandbox/
RUN pip install --no-cache-dir -r /opt/shop/requirements-dev.txt -r /opt/sandbox/requirements.txt

RUN install -d -o sandbox /opt/pgdata
USER sandbox
RUN export PATH=/usr/lib/postgresql/17/bin:$PATH \
 && initdb -D /opt/pgdata -U shop --auth=trust --encoding=UTF8 --locale=C.UTF-8 --wal-segsize=1 --no-sync \
 && echo "CREATE DATABASE shop" | postgres --single -D /opt/pgdata postgres
USER root

COPY --chmod=755 entry.sh /entry.sh

ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GIT_PYTHON_REFRESH=quiet
USER sandbox
WORKDIR /tmp
ENTRYPOINT ["/entry.sh"]
