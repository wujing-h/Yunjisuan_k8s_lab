from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_deployments_match_service_selectors_and_local_images():
    objects = []
    for path in (ROOT / "k8s/base").glob("*.yaml"):
        if path.name != "kustomization.yaml":
            objects.extend(yaml.safe_load_all(path.read_text(encoding="utf-8")))
    deployments = {obj["metadata"]["name"]: obj for obj in objects if obj["kind"] == "Deployment"}
    services = {obj["metadata"]["name"]: obj for obj in objects if obj["kind"] == "Service"}
    assert set(deployments) == set(services) == {"task-service", "compute-service", "result-service"}
    for name, deploy in deployments.items():
        pod = deploy["spec"]["template"]
        assert services[name]["spec"]["selector"] == pod["metadata"]["labels"]
        container = pod["spec"]["containers"][0]
        assert container["image"] == f"cloud-lab/{name}:0.1.0"
        assert container["imagePullPolicy"] == "Never"
        assert (ROOT / f"services/{name.replace('-', '_')}/Dockerfile").exists()
        assert container["resources"]["requests"]["cpu"]
    result = deployments["result-service"]["spec"]
    assert result["replicas"] == 1 and result["strategy"]["type"] == "Recreate"


def test_hpa_is_separate_and_targets_only_compute():
    base = yaml.safe_load((ROOT / "k8s/base/kustomization.yaml").read_text(encoding="utf-8"))
    assert all("hpa" not in path for path in base["resources"])
    hpa = yaml.safe_load((ROOT / "k8s/compute-hpa.yaml").read_text(encoding="utf-8"))
    assert hpa["spec"]["scaleTargetRef"]["name"] == "compute-service"
    assert hpa["spec"]["minReplicas"] < hpa["spec"]["maxReplicas"]
