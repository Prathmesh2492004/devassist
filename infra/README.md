# infra

Terraform for running DevAssist on AWS. CI checks it on every pull request and runs `terraform plan` with fake credentials, so it is known to be valid, but **nothing has been created on AWS**: applying it costs money (see [Cost](#cost)).

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| ALB[Load balancer<br/>ACM certificate]
    GH[GitHub webhooks] -->|HTTPS| ALB
    ALB -->|devassist.example.com| WEB
    ALB -->|api.devassist.example.com| API
    subgraph EC2[EC2 app server: Docker Compose]
        WEB[web] 
        API[api] --> RED[(Redis)]
        WRK[worker] --> RED
        API --> OLL[Ollama]
        WRK --> OLL
    end
    API --> RDS[(RDS Postgres 16<br/>pgvector, private subnets)]
    WRK --> RDS
    EC2 -.logs.-> CW[CloudWatch<br/>logs, alarms, dashboard]
    CW -.email.-> SNS[SNS]
```

## What it creates

| File | Resources |
|---|---|
| [network.tf](network.tf) | VPC with two public subnets (load balancer, app server) and two private ones (database). No NAT gateway. |
| [security.tf](security.tf) | Only the load balancer can reach the app server, and only the app server can reach the database. No SSH port: shell access is through SSM Session Manager. |
| [database.tf](database.tf) | RDS Postgres 16 with pgvector: encrypted, private, 7 days of backups, deletion protection, storage that grows on its own. The password lives in Secrets Manager and never enters Terraform state. |
| [compute.tf](compute.tf) | One EC2 server (`t3.large`, Ubuntu 24.04, IMDSv2 only) running [deploy/compose.yml](deploy/compose.yml): API, worker, web app, Redis and Ollama with the two local models. |
| [load_balancer.tf](load_balancer.tf) | Application Load Balancer, a free ACM certificate validated through Route 53, HTTP redirected to HTTPS, and routing by host name. |
| [registry.tf](registry.tf) | ECR repositories for the API and web images, scanned on push, last 20 images kept. |
| [github_oidc.tf](github_oidc.tf) | A role GitHub Actions assumes with OpenID Connect, so no AWS keys are stored in GitHub. Only `main` may deploy. |
| [monitoring.tf](monitoring.tf) | Container logs in CloudWatch Logs, 8 alarms emailed through SNS (unhealthy API or web app, server errors, slow responses, server and database CPU, database storage and memory), automatic recovery if the server's hardware fails, and a dashboard. |

## How it is checked

The `infra` job in [CI](../.github/workflows/ci.yml) runs on every pull request:

1. `terraform fmt -check` and `terraform validate`.
2. `terraform test`: [tests/plan.tftest.hcl](tests/plan.tftest.hcl) builds the whole stack against a mocked AWS provider and checks the settings that matter most: private encrypted database, password out of state, backups, only the load balancer reaching the server, IMDSv2, the HTTPS redirect, the alarms, and that only `main` can deploy.
3. `terraform plan` with fake credentials ([ci_override.tf.txt](ci_override.tf.txt)). The plan (62 resources) appears in the job summary.
4. `shellcheck` on the deploy script.

To run the same checks locally without installing Terraform:

```bash
cd infra
docker run --rm -v "$PWD:/w" -w /w hashicorp/terraform:1.14 init -backend=false
docker run --rm -v "$PWD:/w" -w /w hashicorp/terraform:1.14 test
```

## Deploying for real

You need an AWS account and a domain with a Route 53 hosted zone.

1. Create an S3 bucket for the state (versioning on), then copy `backend.hcl.example` to `backend.hcl` and `terraform.tfvars.example` to `terraform.tfvars` and fill them in.
2. `terraform init -backend-config=backend.hcl`, `terraform plan`, `terraform apply`. Confirm the alarm email AWS sends you.
3. Put the app's settings in SSM Parameter Store under the `app_settings_prefix` output, one parameter per variable, secrets as `SecureString`. For example `/devassist-prod/app/GITHUB_CLIENT_SECRET`. The names are the ones in [.env.example](../.env.example). The database address and password, URLs and CORS are set for you.
4. In the GitHub repository settings, add the variables `AWS_DEPLOY_ROLE_ARN`, `AWS_REGION`, `ECR_REGISTRY`, `INSTANCE_ID` (from `terraform output`) and `API_URL` (`https://api.<your domain>`).
5. Run the **Deploy** workflow. It builds both images, pushes them to ECR and runs [deploy/deploy.sh](deploy/deploy.sh) on the server through SSM, then checks `/health`. The first deploy also downloads the models (about 2.5 GB).
6. Point the GitHub App's webhook and callback URLs at `https://api.<your domain>`.

Open a shell on the server with `aws ssm start-session --target <instance_id>`.

## Cost

About **$110 to $120 a month** in Mumbai (`ap-south-1`) at on-demand prices, mostly the `t3.large` server (about $65), the load balancer (about $20), RDS `db.t4g.micro` with 20 GB (about $18) and public IPv4 addresses (about $11). The two local models need 8 GB of memory, which is what keeps the server from being smaller; with a hosted model (for example the Claude provider) a `t3.small` would do, at an API cost per question instead. Check current prices in the [AWS Pricing Calculator](https://calculator.aws/).

`terraform destroy` removes everything except the database, which has deletion protection: turn it off first, and a final snapshot is kept.
