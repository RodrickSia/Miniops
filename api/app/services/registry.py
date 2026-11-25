"""Short-lived pull credentials for BYO machines.

Platform and environment images live in the platform's private ECR. Agents have no AWS identity of their own,
so each claimed run carries an ECR authorization token (valid 12 hours) when the image comes from ECR, and
new EC2 machines get one in their user data to pull the agent. The token has the API role's ECR rights:
pull from the platform repositories and push to the environment repository (builds that run on machines).
Other registries are pulled anonymously.
"""

import base64
import logging
import re
import threading
import time

import boto3

log = logging.getLogger(__name__)

ECR_HOST = re.compile(r"^(\d{12})\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com$")
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def registry_auth(image: str) -> dict | None:
    host = image.split("/", 1)[0]
    match = ECR_HOST.match(host)
    if not match:
        return None
    with _lock:
        cached = _cache.get(host)
        if cached and cached[0] > time.time():
            return cached[1]
        try:
            data = boto3.client("ecr", region_name=match.group(2)).get_authorization_token(
                registryIds=[match.group(1)]
            )["authorizationData"][0]
        except Exception as exc:  # the agent falls back to an anonymous pull and reports the error
            log.warning("could not get ECR credentials for %s: %s", host, exc)
            return None
        username, password = base64.b64decode(data["authorizationToken"]).decode().split(":", 1)
        auth = {"registry": host, "username": username, "password": password}
        _cache[host] = (time.time() + 6 * 3600, auth)
        return auth
