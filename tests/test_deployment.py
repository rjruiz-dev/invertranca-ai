"""Tests for Kubernetes manifest validity (Phase 8).

Does NOT require a real cluster — only validates YAML syntax and
required keys.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

K8S_DIR = Path(__file__).resolve().parent.parent / "despliegue" / "kubernetes"


def _load_yaml(path: Path) -> dict:
    """Load and parse a YAML file, returning the parsed dict."""
    with open(path) as fh:
        return yaml.safe_load(fh)


def _list_manifests(pattern: str = "*.yaml") -> list[Path]:
    """Return sorted list of manifest files matching the glob."""
    return sorted(K8S_DIR.glob(pattern))


# ── Syntax: every manifest must parse without error ────────────────────────


@pytest.mark.parametrize("path", _list_manifests())
def test_manifest_parses(path: Path) -> None:
    """Every K8s manifest should be valid YAML."""
    try:
        doc = _load_yaml(path)
    except yaml.YAMLError as exc:
        pytest.fail(f"{path.name}: invalid YAML — {exc}")
    assert doc is not None, f"{path.name}: parsed to None"
    assert isinstance(doc, dict), f"{path.name}: expected dict, got {type(doc).__name__}"


# ── Required keys per kind ──────────────────────────────────────────────────


REQUIRED_KEYS: dict[str, list[str]] = {
    "Namespace": ["apiVersion", "kind", "metadata.name"],
    "ConfigMap": ["apiVersion", "kind", "metadata.name", "metadata.namespace", "data"],
    "Secret": ["apiVersion", "kind", "metadata.name", "metadata.namespace", "stringData"],
    "Deployment": [
        "apiVersion",
        "kind",
        "metadata.name",
        "metadata.namespace",
        "spec.replicas",
        "spec.selector",
        "spec.template.spec.containers",
    ],
    "Service": [
        "apiVersion",
        "kind",
        "metadata.name",
        "metadata.namespace",
        "spec.selector",
        "spec.ports",
    ],
}


def _nested_get(d: dict, dotted: str) -> object:
    """Retrieve a nested key like ``spec.replicas`` from a dict."""
    parts = dotted.split(".")
    current: object = d
    for part in parts:
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


@pytest.mark.parametrize("path", _list_manifests())
def test_manifest_has_required_keys(path: Path) -> None:
    """Each manifest must contain the required keys for its kind."""
    doc = _load_yaml(path)
    kind = doc.get("kind", "")
    expected = REQUIRED_KEYS.get(kind, [])
    if not expected:
        # Unknown kind — skip key check but don't fail
        return

    missing: list[str] = []
    for key in expected:
        value = _nested_get(doc, key)
        if value is None or (isinstance(value, str) and value == ""):
            missing.append(key)

    assert not missing, (
        f"{path.name} ({kind}): missing required keys: {', '.join(missing)}"
    )


# ── Namespace must be consistent ────────────────────────────────────────────


def test_all_manifests_use_same_namespace() -> None:
    """Every namespaced resource should target ``invertranca-ai``."""
    non_namespaced = {"Namespace"}
    namespaces: dict[str, str] = {}

    for path in _list_manifests():
        doc = _load_yaml(path)
        kind = doc.get("kind", "")
        if kind in non_namespaced:
            continue
        ns = doc.get("metadata", {}).get("namespace", "")
        namespaces[path.name] = ns

    bad = {f: ns for f, ns in namespaces.items() if ns != "invertranca-ai"}
    assert not bad, f"Manifests with wrong namespace: {bad}"


# ── Deployment sanity checks ────────────────────────────────────────────────


@pytest.mark.parametrize("path", _list_manifests("*deployment*.yaml"))
def test_deployment_has_at_least_one_container(path: Path) -> None:
    """Every Deployment must have at least one container."""
    doc = _load_yaml(path)
    containers = _nested_get(doc, "spec.template.spec.containers")
    assert containers, f"{path.name}: no containers defined"
    assert len(containers) >= 1, f"{path.name}: expected >=1 container"


@pytest.mark.parametrize("path", _list_manifests("*deployment*.yaml"))
def test_deployment_has_resource_limits(path: Path) -> None:
    """Every deployment container should define resource requests/limits."""
    doc = _load_yaml(path)
    containers = _nested_get(doc, "spec.template.spec.containers")
    if not containers:
        return
    for i, container in enumerate(containers):
        resources = container.get("resources", {})
        has_requests = "requests" in resources
        has_limits = "limits" in resources
        assert has_requests or has_limits, (
            f"{path.name}: container[{i}] ({container.get('name', '?')}) "
            "missing resource requests/limits"
        )


# ── Service sanity checks ──────────────────────────────────────────────────


@pytest.mark.parametrize("path", _list_manifests("*service*.yaml"))
def test_service_has_at_least_one_port(path: Path) -> None:
    """Every Service should define at least one port."""
    doc = _load_yaml(path)
    ports = doc.get("spec", {}).get("ports", [])
    assert ports, f"{path.name}: no ports defined"
    for i, port in enumerate(ports):
        assert "port" in port, f"{path.name}: port[{i}] missing 'port'"


# ── Secret example must NOT contain real-looking keys ───────────────────────


def test_secret_example_contains_placeholders() -> None:
    """secret.example.yaml must use placeholder values, not real keys."""
    path = K8S_DIR / "secret.example.yaml"
    if not path.exists():
        pytest.skip("secret.example.yaml not found")
    doc = _load_yaml(path)
    string_data = doc.get("stringData", {})
    for key, value in string_data.items():
        assert "your-" in value.lower() or "example" in value.lower() or value == "", (
            f"secret.example.yaml: {key} looks like a real value — "
            f"placeholders must contain 'your-' or be empty"
        )
