import logging

from app.models import Deployment
from app.store import Store

log = logging.getLogger("pulsedeploy")


def run_rollout(store: Store, cluster, deployment: Deployment) -> None:
    """Deploy, wait for healthy pods, and undo the change if they never show up."""
    name = f"{deployment.app_name}-{deployment.environment}"

    if cluster is None:
        store.set_status(deployment.id, "healthy", "dry run, nothing was deployed")
        return

    store.set_status(deployment.id, "deploying")
    try:
        previous = cluster.current(name)
    except Exception as error:
        log.exception("could not read %s", name)
        store.set_status(deployment.id, "failed", _reason(error))
        return

    try:
        cluster.apply(name, deployment, exists=previous is not None)
        if cluster.wait_until_healthy(name):
            store.set_status(deployment.id, "healthy", "rollout complete")
            return
        problem = "pods did not become ready in time"
    except Exception as error:
        log.exception("rollout of %s failed", name)
        problem = _reason(error)

    try:
        cluster.restore(name, previous)
        if previous is None:
            store.set_status(deployment.id, "failed", f"{problem}; removed the failed deployment")
        elif cluster.wait_until_healthy(name):
            store.set_status(deployment.id, "rolled_back", f"{problem}; previous version restored")
        else:
            store.set_status(deployment.id, "failed", f"{problem}; rollback is not healthy")
    except Exception as error:
        log.exception("rollback of %s failed", name)
        store.set_status(deployment.id, "failed", f"{problem}; rollback failed: {_reason(error)}")


def _reason(error: Exception) -> str:
    # Kubernetes errors carry headers and bodies we don't want to show to callers.
    return str(getattr(error, "reason", None) or error)[:200]
