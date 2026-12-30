FROM python:3.15.2-slim-bookworm@sha256:498829c717b1e59fc42f0e7865eafe4e04ca0f70a3769d4ae70ba218df54507c
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
    PENNANT_STATE_DIR=/var/lib/pennant PORT=8515
WORKDIR /srv/app
COPY requirements*.txt ./
RUN pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: -r requirements-production.txt && pip check \
    && groupadd -g 10001 pennant && useradd -u 10001 -g pennant -M -s /usr/sbin/nologin pennant \
    && install -d -m 0750 -o pennant -g pennant /var/lib/pennant
COPY . .
ARG REVISION=local
ENV PENNANT_REVISION=${REVISION}
USER 10001:10001
EXPOSE 8515
HEALTHCHECK --start-period=35s --interval=30s --timeout=6s --retries=3 CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/readyz',timeout=5).read()"
CMD ["python","production.py"]
