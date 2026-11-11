#!/usr/bin/env bash
# Installs Docker (if missing) and starts the MiniBricks agent on a Linux machine.
#   curl -fsSL <platform>/install.sh | sudo bash -s -- --url https://minibricks.example.com --token mbr_...
# The agent only makes outbound HTTPS requests to the platform.
set -euo pipefail

URL="" TOKEN="" IMAGE="${MB_AGENT_IMAGE:-}" LABELS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --url) URL="$2"; shift 2 ;;
    --token) TOKEN="$2"; shift 2 ;;
    --image) IMAGE="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
[ -n "$URL" ] && [ -n "$TOKEN" ] && [ -n "$IMAGE" ] || { echo "usage: install.sh --url URL --token TOKEN --image IMAGE" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)" >&2; exit 1; }

if ! command -v docker >/dev/null 2>&1; then
  echo "installing docker"
  if command -v dnf >/dev/null 2>&1; then          # Amazon Linux 2023, Fedora, RHEL
    dnf install -y docker
  elif command -v apt-get >/dev/null 2>&1; then    # Debian, Ubuntu
    apt-get update -y && apt-get install -y docker.io
  else
    curl -fsSL https://get.docker.com | sh
  fi
  systemctl enable --now docker
fi

docker rm -f minibricks-agent >/dev/null 2>&1 || true
docker pull "$IMAGE"
docker run -d --name minibricks-agent --restart=always --network host \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v minibricks-agent:/var/lib/minibricks \
  "$IMAGE" --url "$URL" --token "$TOKEN"
echo "MiniBricks agent started; it appears as online on the Compute page within a few seconds."
