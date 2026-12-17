# syntax=docker/dockerfile:1.7
# MLflow tracking server and model registry. Artifacts are proxied (--serve-artifacts), so runs never need
# S3 credentials of their own. Arguments come from the Helm chart / docker compose.
FROM python:3.11-slim
# OpenTelemetry auto-instrumentation: opentelemetry-bootstrap adds the instrumentations for the libraries it
# finds installed (the web framework, SQLAlchemy, psycopg2, botocore, requests). SQLAlchemy's needs greenlet.
RUN pip install --no-cache-dir "mlflow==3.18.1" "psycopg2-binary>=2.9" "boto3>=1.35" \
      "opentelemetry-distro" "opentelemetry-exporter-otlp-proto-http" "greenlet" \
 && opentelemetry-bootstrap -a requirements | xargs pip install --no-cache-dir \
 && useradd --uid 1000 --create-home mlflow
# Starts `mlflow server`, under opentelemetry-instrument when a collector is set
COPY mb-mlflow-server /usr/local/bin/
# No background job runner: it starts eight worker processes (~240 MB each) for GenAI scorers,
# which MiniBricks does not use.
# Tracing sends only traces, over OTLP/HTTP, and leaves out the probes. The collector address and the
# service name come from the Helm chart; without them the server runs untraced.
ENV MLFLOW_DISABLE_AGENT_HINT=1 \
    MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false \
    OTEL_TRACES_EXPORTER=otlp \
    OTEL_METRICS_EXPORTER=none \
    OTEL_LOGS_EXPORTER=none \
    OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf \
    OTEL_PYTHON_EXCLUDED_URLS="health,version"
USER 1000
EXPOSE 5000
ENTRYPOINT ["mb-mlflow-server"]
CMD ["--host", "0.0.0.0", "--port", "5000"]
