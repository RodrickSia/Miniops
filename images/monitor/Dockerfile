# syntax=docker/dockerfile:1.7
# Drift jobs (FR-9.3): Evidently compares an endpoint's recent inference data with its training data.
# Build context: images/. Evidently 0.7 needs pandas 2 (it imports a helper pandas 3 removed).
FROM python:3.11-slim
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:/opt/minibricks/bin:$PATH PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN useradd --create-home --uid 1000 mb && mkdir -p /opt/minibricks/bin /workspace && chown mb /workspace \
 && python -m venv /opt/venv && /opt/venv/bin/pip install \
      "evidently==0.7.23" "pandas>=2.2,<3" "pyarrow>=18" "requests>=2.32"
COPY common/mb-drift /opt/minibricks/bin/
USER 1000
WORKDIR /workspace
CMD ["mb-drift"]
