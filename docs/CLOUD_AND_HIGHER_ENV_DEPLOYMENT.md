# Cloud & Higher-Environment Deployments (GCP, AWS, Azure, Kubernetes & IaC)

`dotnet-ai-sdlc` cleanly decouples **verification** (Stages 0–2 + `collate-report.py --fail-on-gate`) from **deployment** (Stage 3: `deployments/deploy/deploy.{sh,ps1}`).

That means **every release—whether to your laptop, a home-lab VM, or production GCP/AWS/Azure—must first pass the exact same zero-warning build, 4-tier test pyramid, coverage, SAST, SCA, SBOM, secrets, and license gates** before Stage 3 executes your chosen cloud provider.

---

## How Pluggable Stage 3 Providers Work

Configure `deployments/deploy/deploy.config.json` with a top-level default or per-environment entries under `environments`:

```json
{
  "project_name": "MyDotNetApi",
  "deploy_target": "local",
  "deploy_provider": "docker-compose-local",
  "environments": {
    "staging": {
      "deploy_provider": "gcp-cloud-run",
      "deploy_command": "bash deployments/deploy/providers/deploy-gcp-cloudrun.sh",
      "post_deploy_health_url": "https://staging-api.example.com/health"
    },
    "prod": {
      "deploy_provider": "kubernetes-helm",
      "deploy_command": "helm upgrade --install my-api ./charts/my-api -n prod --set image.tag=$DEPLOY_IMAGE_TAG --atomic --wait",
      "post_deploy_health_url": "https://api.example.com/health"
    }
  }
}
```

Run any configured target through the Master CI Gate:
```bash
bash deployments/ci-gate.sh --target staging
bash deployments/ci-gate.sh --target prod
```
*(Or on Windows PowerShell: `.\deployments\ci-gate.ps1 -Target prod`.)*

When Stage 3 runs your `deploy_command`, it automatically exports:
- `PROJECT_NAME` — configured project name
- `DEPLOY_TARGET` — target name (`staging`, `prod`, etc.)
- `DEPLOY_PROVIDER` — selected provider key
- `DEPLOY_IMAGE_TAG` — current short Git SHA (or override via `DEPLOY_IMAGE_TAG=<tag>`)

If `post_deploy_health_url` is configured, `deploy.{sh,ps1}` automatically probes it (up to 60s) and fails non-zero if the higher environment does not return `200 OK`.

---

## Interactive Setup via Antigravity (`setup-deployment-env`)

Paste [`docs/prompts/SETUP_DEPLOYMENT_PROMPT.md`](./prompts/SETUP_DEPLOYMENT_PROMPT.md) into Antigravity, or run the CLI directly:

```bash
python3 ai-automations/orchestration/setup_deployment_env.py \
  --repo-root . \
  --env-name staging \
  --deploy-target staging \
  --deploy-provider gcp-cloud-run \
  --deploy-command "gcloud run deploy my-api --source . --region europe-west1 --quiet" \
  --post-deploy-health-url "https://my-api-staging.a.run.app/health" \
  --write
```

---

## Ready-to-Use Cloud Provider Recipes

### Google Cloud Platform (GCP)
- **Cloud Run (Serverless Containers):**
  ```json
  {
    "deploy_provider": "gcp-cloud-run",
    "deploy_command": "gcloud builds submit --tag europe-west1-docker.pkg.dev/$GCP_PROJECT/apps/$PROJECT_NAME:$DEPLOY_IMAGE_TAG && gcloud run deploy $PROJECT_NAME --image europe-west1-docker.pkg.dev/$GCP_PROJECT/apps/$PROJECT_NAME:$DEPLOY_IMAGE_TAG --region europe-west1 --platform managed",
    "post_deploy_health_url": "https://my-api-xyz.a.run.app/health"
  }
  ```
- **GKE (Kubernetes + Helm with atomic auto-rollback):**
  ```json
  {
    "deploy_provider": "kubernetes-helm",
    "deploy_command": "docker build -t europe-west1-docker.pkg.dev/$GCP_PROJECT/apps/$PROJECT_NAME:$DEPLOY_IMAGE_TAG . && docker push europe-west1-docker.pkg.dev/$GCP_PROJECT/apps/$PROJECT_NAME:$DEPLOY_IMAGE_TAG && helm upgrade --install $PROJECT_NAME ./charts/api -n $DEPLOY_TARGET --set image.tag=$DEPLOY_IMAGE_TAG --atomic --timeout 5m",
    "post_deploy_health_url": "https://api.example.com/health"
  }
  ```

### Amazon Web Services (AWS)
- **AWS App Runner / ECS Fargate (Serverless Containers):**
  ```json
  {
    "deploy_provider": "aws-ecs",
    "deploy_command": "docker build -t $AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$PROJECT_NAME:$DEPLOY_IMAGE_TAG . && docker push $AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$PROJECT_NAME:$DEPLOY_IMAGE_TAG && aws ecs update-service --cluster $ECS_CLUSTER --service $PROJECT_NAME --force-new-deployment",
    "post_deploy_health_url": "https://api.example.com/health"
  }
  ```
- **Amazon EKS (Kubernetes + Helm):** Use the `kubernetes-helm` recipe above targeting your ECR registry and EKS `kubeconfig`.

### Microsoft Azure
- **Azure Container Apps (Serverless Containers — ideal for `.NET`):**
  ```json
  {
    "deploy_provider": "azure-container-apps",
    "deploy_command": "az acr build --registry $ACR_NAME --image $PROJECT_NAME:$DEPLOY_IMAGE_TAG . && az containerapp update --name $PROJECT_NAME --resource-group $AZ_RG --image $ACR_NAME.azurecr.io/$PROJECT_NAME:$DEPLOY_IMAGE_TAG",
    "post_deploy_health_url": "https://my-api.azurecontainerapps.io/health"
  }
  ```
- **Azure Kubernetes Service (AKS):** Use `az aks get-credentials` + `helm upgrade --install ... --atomic`.

### Terraform, OpenTofu, Pulumi & GitOps (ArgoCD / Flux)
- **Terraform / OpenTofu:**
  ```json
  {
    "deploy_provider": "custom-command",
    "deploy_command": "terraform -chdir=infra/$DEPLOY_TARGET apply -auto-approve -var=\"image_tag=$DEPLOY_IMAGE_TAG\"",
    "post_deploy_health_url": "https://api.example.com/health"
  }
  ```
- **Pulumi:** `"deploy_command": "pulumi up --stack $DEPLOY_TARGET --yes --config imageTag=$DEPLOY_IMAGE_TAG"`
- **Self-Hosted VM / Home Lab (`docker-compose-ssh`):** Configured via `target_host`, `ssh_port`, `ssh_user`, `remote_path`. Supports immutable prebuilt image promotion (`DEPLOY_USE_PREBUILT=true DEPLOY_IMAGE_TAG=<sha>`) with automatic rollback in `remote-deploy.sh`.

---

## Observability in Higher Environments
Point `devsecops.config.json` (`prometheus_url`, `loki_url`, `grafana_url`, `tempo_url`) at your cloud or managed observability endpoints (e.g., Grafana Cloud, Managed Prometheus, self-hosted Loki/Tempo cluster) and export `GRAFANA_API_TOKEN` so `fetch_telemetry.py` and the SRE agents seamlessly audit higher environments over HTTPS.
