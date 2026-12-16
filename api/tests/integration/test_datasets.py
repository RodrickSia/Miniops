"""Dataset catalog with DVC-compatible storage and lineage (FR-7)."""

import hashlib

from tests.integration.conftest import make_project, signup

CSV_V1 = b"age,income,churned\n34,52000.5,0\n51,61000,1\n"
CSV_V2 = CSV_V1 + b"29,48000,0\n"


def _upload(client, headers, slug, content, name="customers", filename="customers.csv"):
    return client.post(
        f"/api/projects/{slug}/datasets",
        data={"name": name, "message": "monthly export"},
        files={"file": (filename, content, "text/csv")},
        headers=headers,
    )


def test_upload_versions_and_dvc_layout(client, s3, mlflow):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    v1 = _upload(client, alice, slug, CSV_V1)
    assert v1.status_code == 201, v1.text
    v1 = v1.json()
    md5 = hashlib.md5(CSV_V1).hexdigest()
    assert v1["version"] == 1 and v1["md5"] == md5 and v1["size_bytes"] == len(CSV_V1)
    assert v1["s3_uri"].endswith(f"{slug}/dvc/files/md5/{md5[:2]}/{md5[2:]}")
    assert v1["schema_info"]["columns"] == [
        {"name": "age", "type": "integer"},
        {"name": "income", "type": "float"},
        {"name": "churned", "type": "integer"},
    ]
    stored = s3.get_object(Bucket="minibricks-data", Key=f"{slug}/dvc/files/md5/{md5[:2]}/{md5[2:]}")[
        "Body"
    ].read()
    assert stored == CSV_V1

    # the same content does not create a version; new content does
    assert _upload(client, alice, slug, CSV_V1).json()["version"] == 1
    assert _upload(client, alice, slug, CSV_V2).json()["version"] == 2

    dvc = client.get(f"/api/projects/{slug}/datasets/customers/versions/1/dvc", headers=alice).text
    assert f"md5: {md5}" in dvc and "path: customers.csv" in dvc
    preview = client.get(f"/api/projects/{slug}/datasets/customers/versions/2/preview", headers=alice).json()
    assert preview["columns"] == ["age", "income", "churned"] and len(preview["rows"]) == 3
    listing = client.get(f"/api/projects/{slug}/datasets", headers=alice).json()
    assert listing[0]["version_count"] == 2 and listing[0]["latest"]["version"] == 2
    url = client.get(f"/api/projects/{slug}/datasets/customers/versions/1/download", headers=alice).json()[
        "url"
    ]
    assert "customers.csv" in url


def test_lineage_from_dataset_to_deployment(client, s3, mlflow, backend):
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    _upload(client, alice, slug, CSV_V1)
    job = client.post(
        f"/api/projects/{slug}/jobs",
        json={"name": "train", "source": {"type": "inline", "code": "x"}, "dataset": {"name": "customers"}},
        headers=alice,
    ).json()
    assert job["dataset_version_id"]
    from app.scheduler.loop import tick

    tick()  # dispatch pre-creates the MLflow run that links job -> model
    mlflow_run = client.get(f"/api/projects/{slug}/runs/{job['id']}", headers=alice).json()["mlflow_run_id"]
    mlflow.runs[mlflow_run]["metrics"] = {"accuracy": 0.97}
    client.post(f"/api/projects/{slug}/models", json={"name": "churn", "run_id": mlflow_run}, headers=alice)
    client.post(
        f"/api/projects/{slug}/deployments",
        json={"name": "churn-api", "model": "churn", "version": "1"},
        headers=alice,
    )

    graph = client.get(f"/api/projects/{slug}/lineage?dataset=customers", headers=alice).json()
    types = sorted(n["type"] for n in graph["nodes"])
    assert types == ["dataset", "deployment", "model", "run"]
    assert len(graph["edges"]) == 3

    # the job payload carries the dataset's presigned URL
    payload = backend.submitted[0]
    assert payload.env["MB_DATASET_NAME"] == "customers" and payload.env["MB_DATASET_URL"].startswith(
        "https://"
    )


def test_eks_keeps_datasets_under_the_project_namespace(client, s3, mlflow, monkeypatch):
    """On EKS the runner role reaches only <data bucket>/<its namespace>/, so datasets live there."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "s3_namespace_folders", True)
    alice = signup(client, "alice")
    slug = make_project(client, alice)["slug"]
    v1 = _upload(client, alice, slug, CSV_V1).json()
    md5 = hashlib.md5(CSV_V1).hexdigest()
    key = f"proj-{slug}/dvc/files/md5/{md5[:2]}/{md5[2:]}"
    assert v1["s3_uri"] == f"s3://minibricks-data/{key}"
    assert s3.get_object(Bucket="minibricks-data", Key=key)["Body"].read() == CSV_V1
    detail = client.get(f"/api/projects/{slug}/datasets/customers/versions/1", headers=alice).json()
    assert detail["dvc_remote"] == f"s3://minibricks-data/proj-{slug}/dvc"
    preview = client.get(f"/api/projects/{slug}/datasets/customers/versions/1/preview", headers=alice)
    assert preview.status_code == 200 and preview.json()["columns"] == ["age", "income", "churned"]
