import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from fastapi.security import APIKeyHeader

from app.config import load_settings
from app.models import Deployment, DeploymentCreate
from app.rollout import run_rollout
from app.store import Busy, Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("pulsedeploy")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    app.state.settings = settings
    app.state.store = Store(settings.db_path)
    app.state.store.fail_interrupted()
    app.state.cluster = None
    if not settings.dry_run:
        from app.kube import Cluster

        app.state.cluster = Cluster(settings.namespace, settings.rollout_timeout)
    log.info("started, dry_run=%s", settings.dry_run)
    yield


app = FastAPI(title="PulseDeploy", version="1.0.0", lifespan=lifespan)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(request: Request, key: str | None = Depends(api_key_header)) -> None:
    expected = request.app.state.settings.api_key
    if not key or not hmac.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(401, "Invalid or missing API key")


protected = [Depends(require_api_key)]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready(request: Request):
    request.app.state.store.counts()  # fails if the database is unreachable
    return {"status": "ready"}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics(request: Request):
    counts = request.app.state.store.counts()
    lines = ["# TYPE pulsedeploy_deployments gauge"]
    lines += [f'pulsedeploy_deployments{{status="{s}"}} {n}' for s, n in counts.items()]
    return "\n".join(lines) + "\n"


@app.post("/deployments", response_model=Deployment, status_code=202, dependencies=protected)
def create_deployment(payload: DeploymentCreate, request: Request, tasks: BackgroundTasks):
    state = request.app.state
    if not payload.image.startswith(state.settings.allowed_images):
        raise HTTPException(422, "Image registry is not allowed")
    try:
        deployment = state.store.create(payload)
    except Busy:
        raise HTTPException(409, "A rollout is already running for this app") from None
    log.info("deployment %s: %s -> %s", deployment.id, deployment.app_name, deployment.image)
    tasks.add_task(run_rollout, state.store, state.cluster, deployment)
    return deployment


@app.get("/deployments", response_model=list[Deployment], dependencies=protected)
def list_deployments(request: Request, limit: int = Query(50, ge=1, le=200)):
    return request.app.state.store.list(limit)


@app.get("/deployments/{deployment_id}", response_model=Deployment, dependencies=protected)
def get_deployment(deployment_id: int, request: Request):
    deployment = request.app.state.store.get(deployment_id)
    if deployment is None:
        raise HTTPException(404, "Deployment not found")
    return deployment
