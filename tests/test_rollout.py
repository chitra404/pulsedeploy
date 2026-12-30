from types import SimpleNamespace as NS

import pytest

from app.kube import Cluster, build_deployment, is_rolled_out
from app.models import DeploymentCreate
from app.rollout import run_rollout
from app.store import Store

SPEC = DeploymentCreate(app_name="demo", image="ghcr.io/example/demo:2.0")


class FakeCluster:
    def __init__(self, previous, health):
        self.previous = previous
        self.health = iter(health)
        self.restored = False

    def current(self, name):
        return self.previous

    def apply(self, name, spec, exists):
        pass

    def restore(self, name, previous):
        self.restored = True

    def wait_until_healthy(self, name):
        return next(self.health)


@pytest.mark.parametrize(
    "previous, health, status, restored",
    [
        (None, [True], "healthy", False),
        ("old", [False, True], "rolled_back", True),
        ("old", [False, False], "failed", True),
        (None, [False], "failed", True),
    ],
)
def test_rollout_outcomes(tmp_path, previous, health, status, restored):
    store = Store(str(tmp_path / "test.db"))
    deployment = store.create(SPEC)
    cluster = FakeCluster(previous, health)

    run_rollout(store, cluster, deployment)

    assert store.get(deployment.id).status == status
    assert cluster.restored is restored


def test_restart_clears_stuck_rollouts(tmp_path):
    store = Store(str(tmp_path / "test.db"))
    deployment = store.create(SPEC)

    store.fail_interrupted()

    assert store.get(deployment.id).status == "failed"


def test_pod_is_locked_down():
    pod = build_deployment("demo-development", SPEC).spec.template.spec

    assert pod.automount_service_account_token is False
    assert pod.containers[0].security_context.allow_privilege_escalation is False


@pytest.mark.parametrize(
    "available, total, expected",
    [
        (2, 2, True),
        (1, 2, False),
        (2, 3, False),
    ],
)
def test_is_rolled_out(available, total, expected):
    deployment = NS(
        metadata=NS(generation=1),
        spec=NS(replicas=2),
        status=NS(
            observed_generation=1,
            replicas=total,
            updated_replicas=2,
            available_replicas=available,
        ),
    )

    assert is_rolled_out(deployment) is expected


def test_restore_removes_failed_deployment_and_managed_service():
    cluster = Cluster.__new__(Cluster)
    cluster.namespace = "pulsedeploy-apps"

    calls = []

    class FakeApps:
        def delete_namespaced_deployment(self, name, namespace):
            calls.append(("delete_deployment", name, namespace))

    class FakeCore:
        def read_namespaced_service(self, name, namespace):
            return NS(metadata=NS(labels={"app.kubernetes.io/managed-by": "pulsedeploy"}))

        def delete_namespaced_service(self, name, namespace):
            calls.append(("delete_service", name, namespace))

    cluster.apps = FakeApps()
    cluster.core = FakeCore()

    cluster.restore("demo-development", None)

    assert calls == [
        ("delete_deployment", "demo-development", "pulsedeploy-apps"),
        ("delete_service", "demo-development", "pulsedeploy-apps"),
    ]


def test_restore_preserves_unmanaged_service():
    cluster = Cluster.__new__(Cluster)
    cluster.namespace = "pulsedeploy-apps"

    class FakeApps:
        def delete_namespaced_deployment(self, name, namespace):
            pass

    class FakeCore:
        def read_namespaced_service(self, name, namespace):
            return NS(metadata=NS(labels={"app": "another-project"}))

        def delete_namespaced_service(self, name, namespace):
            pytest.fail("Must not delete an unmanaged Service")

    cluster.apps = FakeApps()
    cluster.core = FakeCore()

    cluster.restore("demo-development", None)
