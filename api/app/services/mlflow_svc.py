"""MLflow integration (D12): per-project experiments, the model registry, aliases and run metrics.

MLflow has no project-level access control of its own, so the API enforces it: experiments live under
`/projects/<slug>/` and registered models are named `<slug>.<model>`.
"""

import logging
from dataclasses import dataclass, field
from functools import lru_cache

from app.config import get_settings

log = logging.getLogger(__name__)


def experiment_path(slug: str, name: str) -> str:
    return f"/projects/{slug}/{name}"


def model_full_name(slug: str, name: str) -> str:
    return name if name.startswith(f"{slug}.") else f"{slug}.{name}"


def model_short_name(slug: str, full: str) -> str:
    return full[len(slug) + 1 :] if full.startswith(f"{slug}.") else full


@dataclass
class ModelVersionInfo:
    name: str
    version: str
    run_id: str | None
    source: str | None
    status: str
    created_at: int | None
    aliases: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    params: dict[str, str] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)


class MlflowService:
    def __init__(self, tracking_uri: str) -> None:
        import mlflow
        from mlflow.tracking import MlflowClient

        mlflow.set_tracking_uri(tracking_uri)
        self.mlflow = mlflow
        self.client = MlflowClient(tracking_uri=tracking_uri, registry_uri=tracking_uri)

    # experiments & runs ----------------------------------------------------------------------
    def ensure_experiment(self, slug: str, name: str) -> str:
        path = experiment_path(slug, name)
        exp = self.client.get_experiment_by_name(path)
        if exp is not None:
            return exp.experiment_id
        return self.client.create_experiment(path, tags={"mb.project": slug})

    def create_run(self, slug: str, experiment: str, run_name: str, tags: dict[str, str]) -> str:
        exp_id = self.ensure_experiment(slug, experiment)
        run = self.client.create_run(exp_id, run_name=run_name, tags={"mb.project": slug, **tags})
        return run.info.run_id

    def set_run_tags(self, run_id: str, tags: dict[str, str]) -> None:
        for key, value in tags.items():
            self.client.set_tag(run_id, key, value)

    def list_experiments(self, slug: str) -> list[dict]:
        exps = self.client.search_experiments(
            filter_string=f"name LIKE '/projects/{slug}/%'", max_results=200
        )
        return [
            {
                "id": e.experiment_id,
                "name": e.name.removeprefix(f"/projects/{slug}/"),
                "path": e.name,
                "last_update_time": e.last_update_time,
                "creation_time": e.creation_time,
            }
            for e in exps
        ]

    def experiment_belongs(self, slug: str, experiment_id: str) -> bool:
        exp = self.client.get_experiment(experiment_id)
        return exp.name.startswith(f"/projects/{slug}/")

    def search_runs(self, experiment_ids: list[str], max_results: int = 100) -> list[dict]:
        if not experiment_ids:
            return []
        runs = self.client.search_runs(
            experiment_ids, max_results=max_results, order_by=["attributes.start_time DESC"]
        )
        return [self._run_dict(r) for r in runs]

    def get_run(self, run_id: str) -> dict | None:
        try:
            return self._run_dict(self.client.get_run(run_id))
        except Exception:
            return None

    @staticmethod
    def _run_dict(run) -> dict:
        return {
            "run_id": run.info.run_id,
            "run_name": run.info.run_name,
            "experiment_id": run.info.experiment_id,
            "status": run.info.status,
            "start_time": run.info.start_time,
            "end_time": run.info.end_time,
            "metrics": dict(run.data.metrics),
            "params": dict(run.data.params),
            "tags": {k: v for k, v in run.data.tags.items() if not k.startswith("mlflow.log-model")},
        }

    # registry --------------------------------------------------------------------------------
    def list_models(self, slug: str) -> list[dict]:
        models = self.client.search_registered_models(filter_string=f"name LIKE '{slug}.%'", max_results=200)
        out = []
        for m in models:
            latest = max((int(v.version) for v in m.latest_versions or []), default=0)
            out.append(
                {
                    "name": model_short_name(slug, m.name),
                    "full_name": m.name,
                    "description": m.description or "",
                    "aliases": {a: v for a, v in (m.aliases or {}).items()},
                    "latest_version": str(latest) if latest else None,
                    "last_updated": m.last_updated_timestamp,
                }
            )
        return out

    def register(self, full_name: str, run_id: str, artifact_path: str, tags: dict[str, str]) -> str:
        try:
            self.client.get_registered_model(full_name)
        except Exception:
            self.client.create_registered_model(full_name, tags={"mb.project": full_name.split(".")[0]})
        mv = self.mlflow.register_model(f"runs:/{run_id}/{artifact_path}", full_name, tags=tags)
        return str(mv.version)

    def versions(self, full_name: str) -> list[ModelVersionInfo]:
        versions = self.client.search_model_versions(f"name='{full_name}'", max_results=200)
        model = self.client.get_registered_model(full_name)
        alias_map: dict[str, list[str]] = {}
        for alias, version in (model.aliases or {}).items():
            alias_map.setdefault(str(version), []).append(alias)
        out = []
        for v in sorted(versions, key=lambda x: int(x.version), reverse=True):
            info = self._version_info(v, alias_map.get(str(v.version), []))
            out.append(info)
        return out

    def get_version(self, full_name: str, version: str) -> ModelVersionInfo:
        v = self.client.get_model_version(full_name, version)
        model = self.client.get_registered_model(full_name)
        aliases = [a for a, ver in (model.aliases or {}).items() if str(ver) == str(version)]
        return self._version_info(v, aliases)

    def resolve_alias(self, full_name: str, alias: str) -> str:
        return str(self.client.get_model_version_by_alias(full_name, alias).version)

    def set_alias(self, full_name: str, alias: str, version: str) -> None:
        self.client.set_registered_model_alias(full_name, alias, version)

    def versions_for_run(self, run_id: str) -> list[dict]:
        found = self.client.search_model_versions(f"run_id='{run_id}'")
        return [{"name": v.name, "version": str(v.version)} for v in found]

    def project_model_versions(self, slug: str) -> list[dict]:
        found = self.client.search_model_versions(f"name LIKE '{slug}.%'", max_results=1000)
        return [{"name": v.name, "version": str(v.version), "run_id": v.run_id} for v in found]

    def _version_info(self, v, aliases: list[str]) -> ModelVersionInfo:
        metrics: dict[str, float] = {}
        params: dict[str, str] = {}
        if v.run_id:
            try:
                run = self.client.get_run(v.run_id)
                metrics = dict(run.data.metrics)
                params = dict(run.data.params)
            except Exception:
                log.warning("run %s of %s v%s is gone", v.run_id, v.name, v.version)
        return ModelVersionInfo(
            name=v.name,
            version=str(v.version),
            run_id=v.run_id,
            source=v.source,
            status=v.status,
            created_at=v.creation_timestamp,
            aliases=sorted(aliases),
            metrics=metrics,
            params=params,
            tags=dict(v.tags or {}),
        )


_override = None


@lru_cache
def _default() -> MlflowService:
    return MlflowService(get_settings().mlflow_tracking_uri)


def get_mlflow():
    return _override or _default()


def set_mlflow(service) -> None:
    global _override
    _override = service
