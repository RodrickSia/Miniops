# syntax=docker/dockerfile:1.7
# Creates and destroys BYO EC2 machines: applies infra/terraform/modules/compute-node with one S3 state per
# machine, as the platform's terraform-runner service account (EKS Pod Identity). Built from the repository
# root so the module is baked in:  docker build -f images/terraform-runner/Dockerfile .
FROM hashicorp/terraform:1.17.3
RUN apk add --no-cache bash ca-certificates \
 && adduser -D -u 1000 runner
ENV TF_IN_AUTOMATION=1 \
    TF_INPUT=0 \
    CHECKPOINT_DISABLE=1
COPY infra/terraform/modules/compute-node /runner/compute-node
COPY images/terraform-runner/run.sh images/terraform-runner/terraformrc /runner/
# Providers are downloaded at build time into a local mirror; at run time Terraform installs only from it
# (terraformrc), checked against the lock file's hashes, so a launch never depends on the registry.
RUN terraform -chdir=/runner/compute-node providers mirror /opt/terraform/plugins \
 && chmod -R a+rX /opt/terraform /runner
ENV TF_CLI_CONFIG_FILE=/runner/terraformrc
USER 1000
WORKDIR /tmp
ENTRYPOINT ["/runner/run.sh"]
