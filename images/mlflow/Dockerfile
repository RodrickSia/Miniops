# syntax=docker/dockerfile:1.7
# MLflow tracking server and model registry. Artifacts are proxied (--serve-artifacts), so runs never need
# S3 credentials of their own. Arguments come from the Helm chart / docker compose.
FROM python:3.11-slim
RUN pip install --no-cache-dir "mlflow==3.18.1" "psycopg2-binary>=2.9" "boto3>=1.35" \
 && useradd --uid 1000 --create-home mlflow
# No background job runner: it starts eight worker processes (~240 MB each) for GenAI scorers,
# which MiniBricks does not use.
ENV MLFLOW_DISABLE_AGENT_HINT=1 \
    MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false
USER 1000
EXPOSE 5000
ENTRYPOINT ["mlflow", "server"]
CMD ["--host", "0.0.0.0", "--port", "5000"]
