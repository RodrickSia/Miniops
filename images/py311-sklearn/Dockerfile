# syntax=docker/dockerfile:1.7
# Base environment "py311-sklearn" (FR-3.1): Python 3.11 with scikit-learn, XGBoost, LightGBM, pandas, MLflow,
# DVC and JupyterLab, plus the platform's entrypoints (mb-run, mb-notebook, mb-serve). Build context: images/
FROM python:3.11-slim

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl ca-certificates libgomp1 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 --shell /bin/bash mb \
 && mkdir -p /workspace /opt/minibricks/bin \
 && chown mb:mb /workspace

ENV VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:/opt/minibricks/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MPLBACKEND=Agg \
    MLFLOW_DISABLE_AGENT_HINT=1

# the virtualenv belongs to the run user so %pip install and extra requirements work without root
RUN python -m venv /opt/venv && chown -R mb:mb /opt/venv
USER 1000
COPY py311-sklearn/requirements.txt /tmp/requirements.txt
RUN pip install --upgrade pip && pip install -r /tmp/requirements.txt

COPY common/mb-run common/mb-notebook common/mb-serve /opt/minibricks/bin/
COPY common/mb_serving.py /opt/minibricks/
COPY common/ipython_kernel_config.py /opt/venv/etc/ipython/ipython_kernel_config.py
WORKDIR /workspace
CMD ["bash"]
