# syntax=docker/dockerfile:1.7
# Base environment "py311-torch-cpu": py311-sklearn plus PyTorch (CPU wheels). Build context: images/
ARG BASE_IMAGE=minibricks/py311-sklearn:latest
FROM ${BASE_IMAGE}
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision torchaudio \
 && pip install "lightning>=2.4" "torchmetrics>=1.6"
