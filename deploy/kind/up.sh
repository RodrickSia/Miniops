#!/usr/bin/env bash
# Test the Helm chart on a local Kubernetes cluster: kind, Traefik, in-cluster stand-ins for RDS and S3,
# then MiniBricks from the locally built images (make images first). Re-running upgrades in place.
set -euo pipefail
cd "$(dirname "$0")/../.."
CTX=kind-minibricks
TAG=${TAG:-dev}

kind get clusters 2>/dev/null | grep -qx minibricks || kind create cluster --config deploy/kind/cluster.yaml
for image in api ui mlflow py311-sklearn serving monitor; do
  kind load docker-image "minibricks/$image:$TAG" --name minibricks
done

helm --kube-context $CTX upgrade --install traefik traefik --repo https://traefik.github.io/charts \
  --version 43.3.0 -n traefik --create-namespace -f deploy/kind/traefik-values.yaml --wait
kubectl --context $CTX create namespace minibricks --dry-run=client -o yaml | kubectl --context $CTX apply -f -
kubectl --context $CTX apply -f deploy/kind/deps.yaml
kubectl --context $CTX -n minibricks rollout status deploy/postgres deploy/s3 --timeout=180s
helm --kube-context $CTX upgrade --install minibricks deploy/helm/minibricks -n minibricks \
  -f deploy/kind/values.yaml --set image.tag="$TAG" --wait --timeout 10m

echo "MiniBricks on kind: http://localhost:8090  (make kind-e2e runs the lifecycle check on serverless compute)"
