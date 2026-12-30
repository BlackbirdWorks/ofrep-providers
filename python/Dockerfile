# syntax=docker/dockerfile:1.19
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
ARG PIP_INDEX_URL PIP_EXTRA_INDEX_URL PIP_TRUSTED_HOST
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt ./
RUN --mount=type=secret,id=ca \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install --no-cache-dir --require-hashes --no-deps -r requirements.txt
COPY driver.py ./
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=5s --start-period=60s CMD ["python", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+(os.environ.get('PORT') or '8080')+'/v1/health',timeout=5)"]
ENTRYPOINT ["python", "/app/driver.py"]
