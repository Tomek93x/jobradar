"""The Uptime Kuma manifest: public host with TLS, persistent data, non-root, no secrets."""

import re
from pathlib import Path
from typing import Any

import yaml

MANIFEST = Path(__file__).resolve().parents[1] / "deploy" / "monitoring" / "uptime-kuma.yaml"
HOST = "status.tomaszherman.eu"


def documents() -> dict[str, dict[str, Any]]:
    docs = [d for d in yaml.safe_load_all(MANIFEST.read_text(encoding="utf-8")) if d]
    return {d["kind"]: d for d in docs}


def test_all_resources_live_in_monitoring_namespace() -> None:
    docs = documents()
    assert set(docs) == {"Namespace", "PersistentVolumeClaim", "Deployment", "Service", "Ingress"}
    assert docs["Namespace"]["metadata"]["name"] == "monitoring"
    for kind, doc in docs.items():
        if kind != "Namespace":
            assert doc["metadata"]["namespace"] == "monitoring", kind


def test_ingress_serves_status_host_over_https() -> None:
    ingress = documents()["Ingress"]
    annotations = ingress["metadata"]["annotations"]
    assert annotations["cert-manager.io/cluster-issuer"] == "letsencrypt-prod"
    assert (
        "infra-redirect-https@kubernetescrd"
        in annotations["traefik.ingress.kubernetes.io/router.middlewares"]
    )
    assert ingress["spec"]["ingressClassName"] == "traefik"
    assert ingress["spec"]["tls"][0]["hosts"] == [HOST]
    assert [rule["host"] for rule in ingress["spec"]["rules"]] == [HOST]


def test_data_is_on_a_persistent_volume() -> None:
    docs = documents()
    pod = docs["Deployment"]["spec"]["template"]["spec"]
    claim = docs["PersistentVolumeClaim"]["metadata"]["name"]
    assert pod["volumes"] == [{"name": "data", "persistentVolumeClaim": {"claimName": claim}}]
    mounts = pod["containers"][0]["volumeMounts"]
    assert {"name": "data", "mountPath": "/app/data"} in mounts
    # SQLite on a ReadWriteOnce volume: never two pods at once
    assert docs["Deployment"]["spec"]["replicas"] == 1
    assert docs["Deployment"]["spec"]["strategy"] == {"type": "Recreate"}


def test_runs_as_non_root_with_a_pinned_image_and_memory_limit() -> None:
    pod = documents()["Deployment"]["spec"]["template"]["spec"]
    assert pod["securityContext"]["runAsNonRoot"] is True
    container = pod["containers"][0]
    assert re.fullmatch(r"louislam/uptime-kuma:\d+\.\d+\.\d+-slim-rootless", container["image"])
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["resources"]["limits"]["memory"]


def test_no_secrets_in_the_manifest() -> None:
    assert "kind: Secret" not in MANIFEST.read_text(encoding="utf-8")
    container = documents()["Deployment"]["spec"]["template"]["spec"]["containers"][0]
    for env in container.get("env", []):
        assert not re.search(r"(?i)pass|token|secret|key", env["name"]), env["name"]
