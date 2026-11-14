# syntax=docker/dockerfile:1.7
# Base environment "py311-torch-cpu" (FR-3.1): py311-sklearn plus PyTorch (CPU wheels) and ONNX Runtime.
# Build context: images/
ARG BASE_IMAGE=minibricks/py311-sklearn:latest
FROM ${BASE_IMAGE}
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision torchaudio \
 && pip install "lightning>=2.4" "torchmetrics>=1.6" "onnx>=1.17" "onnxruntime>=1.20"
