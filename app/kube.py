import time

from kubernetes import client, config
from kubernetes.client.rest import ApiException

from app.models import DeploymentCreate

MANAGED_BY = {"app.kubernetes.io/managed-by": "pulsedeploy"}


class Cluster:
    def __init__(self, namespace: str, timeout: int):
        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()

        self.namespace = namespace
        self.timeout = timeout
        self.apps = client.AppsV1Api()
        self.core = client.CoreV1Api()

    def current(self, name: str):
        try:
            found = self.apps.read_namespaced_deployment(name, self.namespace)
        except ApiException as error:
            if error.status == 404:
                return None
            raise

        if (found.metadata.labels or {}).get("app.kubernetes.io/managed-by") != "pulsedeploy":
            raise RuntimeError(f"{name} exists but is not managed by PulseDeploy")

        return found

    def apply(self, name: str, spec: DeploymentCreate, exists: bool) -> None:
        body = build_deployment(name, spec)

        if exists:
            self.apps.replace_namespaced_deployment(name, self.namespace, body)
        else:
            self.apps.create_namespaced_deployment(self.namespace, body)

        self._ensure_service(name)

    def restore(self, name: str, previous) -> None:
        """Restore the old version or clean up a failed first deployment."""
        if previous is None:
            try:
                self.apps.delete_namespaced_deployment(name, self.namespace)
            except ApiException as error:
                if error.status != 404:
                    raise

            try:
                service = self.core.read_namespaced_service(name, self.namespace)

                if (service.metadata.labels or {}).get(
                    "app.kubernetes.io/managed-by"
                ) == "pulsedeploy":
                    self.core.delete_namespaced_service(name, self.namespace)

            except ApiException as error:
                if error.status != 404:
                    raise

            return

        previous.metadata.resource_version = None
        self.apps.replace_namespaced_deployment(name, self.namespace, previous)

    def wait_until_healthy(self, name: str) -> bool:
        deadline = time.monotonic() + self.timeout

        while time.monotonic() < deadline:
            deployment = self.apps.read_namespaced_deployment(name, self.namespace)

            if is_rolled_out(deployment):
                return True

            time.sleep(2)

        return False

    def _ensure_service(self, name: str) -> None:
        service = client.V1Service(
            metadata=client.V1ObjectMeta(
                name=name,
                labels=MANAGED_BY,
            ),
            spec=client.V1ServiceSpec(
                selector={"app": name},
                ports=[
                    client.V1ServicePort(
                        port=80,
                        target_port="http",
                    )
                ],
            ),
        )

        try:
            self.core.create_namespaced_service(self.namespace, service)
        except ApiException as error:
            if error.status != 409:
                raise


def is_rolled_out(deployment) -> bool:
    status = deployment.status
    wanted = deployment.spec.replicas

    return (
        (status.observed_generation or 0) >= deployment.metadata.generation
        and (status.replicas or 0) == wanted
        and (status.updated_replicas or 0) == wanted
        and (status.available_replicas or 0) == wanted
    )


def build_deployment(name: str, spec: DeploymentCreate):
    container = client.V1Container(
        name="app",
        image=spec.image,
        ports=[
            client.V1ContainerPort(
                name="http",
                container_port=spec.port,
            )
        ],
        readiness_probe=client.V1Probe(
            tcp_socket=client.V1TCPSocketAction(port="http"),
            period_seconds=5,
        ),
        resources=client.V1ResourceRequirements(
            requests={"cpu": "50m", "memory": "64Mi"},
            limits={"cpu": "500m", "memory": "256Mi"},
        ),
        security_context=client.V1SecurityContext(
            allow_privilege_escalation=False,
            capabilities=client.V1Capabilities(drop=["ALL"]),
        ),
    )

    return client.V1Deployment(
        metadata=client.V1ObjectMeta(
            name=name,
            labels=MANAGED_BY,
        ),
        spec=client.V1DeploymentSpec(
            replicas=spec.replicas,
            selector=client.V1LabelSelector(match_labels={"app": name}),
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(labels={"app": name, **MANAGED_BY}),
                spec=client.V1PodSpec(
                    containers=[container],
                    automount_service_account_token=False,
                ),
            ),
        ),
    )
