# 予備実験で使用した Python 3.12.16 の公式 slim イメージ。
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

WORKDIR /app
COPY research_tools/infra/requirements.lock /app/research_tools/infra/requirements.lock
RUN python -m pip install --disable-pip-version-check --no-cache-dir \
        --only-binary=:all: --no-deps -r /app/research_tools/infra/requirements.lock \
    && python -m pip check

COPY research_tools/infra/check_env.py /app/research_tools/infra/check_env.py
USER 1000:1000
