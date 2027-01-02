# One image for all five services. The code is not in it: the running release is mounted at /srv.
FROM python:3.12-slim
COPY shop/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --uid 10001 shop
USER shop
ENV PYTHONPATH=/srv:/traffic PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
CMD ["sh", "-c", "exec uvicorn app.$SERVICE.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log"]
