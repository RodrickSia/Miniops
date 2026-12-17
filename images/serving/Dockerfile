# syntax=docker/dockerfile:1.7
# Minimal serving image, used when a model's training environment is unknown. Build context: images/
FROM python:3.11-slim
ARG DEBIAN_FRONTEND=noninteractive
# libgomp1: OpenMP runtime that LightGBM loads
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 mb && mkdir -p /opt/minibricks/bin /workspace && chown mb /workspace
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:/opt/minibricks/bin:$PATH PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    MLFLOW_DISABLE_AGENT_HINT=1
RUN python -m venv /opt/venv && /opt/venv/bin/pip install \
      "mlflow==3.18.1" "scikit-learn>=1.6" "xgboost-cpu>=3.0" "lightgbm>=4.5" \
      "pandas>=2.2" "numpy>=2.1" "scipy>=1.14" "pyarrow>=18" \
      "fastapi>=0.115" "uvicorn[standard]>=0.32" "prometheus-client>=0.21" "boto3>=1.35" \
      "opentelemetry-sdk" "opentelemetry-exporter-otlp-proto-http" "opentelemetry-instrumentation-fastapi"
COPY common/mb-serve /opt/minibricks/bin/
COPY common/mb_serving.py /opt/minibricks/
USER 1000
WORKDIR /workspace
EXPOSE 8080
CMD ["mb-serve"]
