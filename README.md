# PulseDeploy

A small API that deploys container images to Kubernetes, waits for the pods to become ready,
and rolls back if they don't.

## How it works

1. `POST /deployments` checks the API key and input, then saves the request in SQLite.
2. A background task creates or updates a Deployment and Service in `pulsedeploy-apps`.
3. It waits for the new pods to be ready.
4. If they aren't ready in time, the previous version is restored.

Status goes `requested` → `deploying` → `healthy`, `rolled_back` or `failed`.

## Run locally (dry run, no cluster needed)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export API_KEY=$(openssl rand -hex 32)
echo $API_KEY
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs, press **Authorize** and paste the key.

With Docker: `cp .env.example .env`, fill in `API_KEY`, then `docker compose up --build`.

## Deploy to Kubernetes (kind)

```bash
kind create cluster
docker build -t pulsedeploy:1.0.0 .
kind load docker-image pulsedeploy:1.0.0
kubectl apply -f k8s/pulsedeploy.yaml
export API_KEY=$(openssl rand -hex 32)
kubectl -n pulsedeploy create secret generic pulsedeploy --from-literal=api-key=$API_KEY
kubectl -n pulsedeploy rollout status deploy/pulsedeploy
kubectl -n pulsedeploy port-forward svc/pulsedeploy 8000:80
```

## Try a deploy and a rollback

In a second terminal, with the same `API_KEY`:

```bash
deploy() {
  curl -s http://127.0.0.1:8000/deployments \
    -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
    -d "{\"app_name\":\"web\",\"image\":\"$1\"}"
}

deploy docker.io/nginxinc/nginx-unprivileged:1.27-alpine   # becomes healthy
deploy docker.io/nginxinc/nginx-unprivileged:no-such-tag   # rolls back (after about 2 min)

curl -s http://127.0.0.1:8000/deployments -H "X-API-Key: $API_KEY"
```

Wait for the first one to be `healthy` before sending the second.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `API_KEY` | required | At least 24 characters |
| `DRY_RUN` | `true` | Set `false` to change a real cluster |
| `DB_PATH` | `pulsedeploy.db` | SQLite file |
| `TARGET_NAMESPACE` | `pulsedeploy-apps` | Where apps are deployed |
| `ALLOWED_IMAGES` | `ghcr.io/,docker.io/library/,docker.io/nginxinc/` | Allowed image prefixes, each ending in `/` |
| `ROLLOUT_TIMEOUT` | `120` | Seconds to wait for ready pods |

The default `ghcr.io/` allows anyone's image there. Narrow it to `ghcr.io/your-name/` for real use.

## Limits

- One replica only, because of SQLite. Use Postgres and a job queue to scale out.
- A restart during a rollout marks it `failed`; check the cluster afterwards.
- One shared API key, no user accounts.
- "Healthy" means the port accepts connections, not that the app behaves correctly.
- Keep it behind port-forward, or add TLS before exposing it.

## Tests

```bash
ruff check . && pytest -q
```
