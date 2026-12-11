# ExamVault — Past Exam & Verified Solution Archive

**CSE363 Cloud Computing (Fall 2026) — Core MVP**

ExamVault is a containerized web archive for university past exams and peer-verified solution keys, built for **AWS Academy Learner Lab (`us-east-1`)** with full local AWS emulation via **Floci**.

## Architecture Overview

- **Application:** Python 3.12 + FastAPI + server-rendered Jinja2 templates + clean minimal CSS (no Node/React build step). Core domain logic lives in `app/services/` decoupled from HTTP routes so future extensions (such as an optional MCP container exposing `search_exams`, `check_solution_status`, and `request_solution_review`) can be mounted without rewriting the core app.
- **Storage Split:**
  - **PostgreSQL 16** on a dedicated **5 GB `gp3` Amazon EBS** volume (`/mnt/ebs/pgdata`), bound strictly to the internal `examvault_net` Docker network (port `5432` is never exposed on the host or Security Group).
  - **Private Amazon S3** bucket (all 4 Block Public Access settings enabled + **Bucket Versioning** enabled), storing PDFs under immutable object keys (`exams/{id}/document.pdf`) and serving browsers exclusively via short-lived **120-second SigV4 presigned URLs**.
- **AWS Networking & IAM:** Custom `10.10.0.0/16` VPC with Public Subnet (`10.10.1.0/24 -> IGW`), intentionally empty Private Subnet (`10.10.2.0/24`, no IGW/NAT Gateway), single `t3.micro` EC2 instance with pre-existing `LabInstanceProfile` (`LabRole`, zero hard-coded AWS keys, IMDSv2 hop limit = 2 for containerized `boto3`), and dynamic Public IPv4 (no Elastic IP).

## Repository Layout

```text
examvault/
├── app/
│   ├── Dockerfile                # Optimized multi-stage, non-root appuser, HEALTHCHECK
│   ├── Dockerfile.baseline       # Unoptimized baseline for Docker comparison report
│   ├── config.py                 # Env configuration
│   ├── db.py                     # PostgreSQL 16 pool + idempotent schema init
│   ├── floci_init.py             # One-shot Floci bucket + BPA + versioning bootstrap
│   ├── main.py                   # FastAPI entrypoint & SessionMiddleware
│   ├── s3_client.py              # Dual-endpoint SigV4 S3 client (Floci + AWS EC2)
│   ├── security.py               # PBKDF2-HMAC-SHA256 hashing & PDF validation
│   ├── seed.py                   # Idempotent synthetic demo user seeder
│   ├── services/                 # Decoupled business logic layer (bonus-ready)
│   ├── web/                      # Jinja2 route handlers & session helpers
│   ├── templates/                # Server-rendered HTML templates
│   └── static/css/styles.css     # Dark obsidian (#0F172A) / light platinum (#F8FAFC) CSS
├── compose.yaml                  # Production / EC2 Docker Compose stack
├── compose.dev.yaml              # Local Floci override (maps port 8000, injects Floci)
├── infra/terraform/              # Modular AWS Learner Lab + Floci Terraform IaC
├── scripts/
│   ├── ec2_bootstrap.sh          # Idempotent EC2 Docker + Nitro-safe EBS mount + up
│   ├── aws_ops.sh                # AWS CLI ops (status, snapshot, versions, iam-deny-test, cleanup-check)
│   ├── compare_docker.sh         # Baseline vs. optimized Docker size/security comparison
│   ├── generate_dummy_pdfs.py    # Pure-Python generator for 3 synthetic test PDFs
│   └── smoke_test.py             # End-to-end automated verification script
└── docs/                         # Verification T1-T8, IAM matrix, ADRs, cleanup checklist
```

---

## 1. Local Quick Start (Zero Manual Setup with Floci)

Start PostgreSQL 16, Floci (local S3 emulator), the one-shot `floci-init` bucket initializer, and the ExamVault FastAPI app with a single command:

```bash
docker compose -f compose.yaml -f compose.dev.yaml up --build
```

Open **http://localhost:8000** in your browser.

### Seeded Synthetic Demo Accounts

| Username | Password | Role |
| :--- | :--- | :--- |
| `student1` | `StudentPass123!` | `student` |
| `student2` | `StudentPass123!` | `student` |
| `reviewer1` | `ReviewerPass123!` | `reviewer` |

*(You can also run the idempotent seed script manually at any time: `docker compose exec api python -m app.seed`.)*

> These public demo passwords work **only locally** (`APP_ENV=development`). On EC2 (`APP_ENV=production`) a demo account is created only if you set your own `DEMO_*_PASSWORD` in `.env`. See Step C.

### Run End-to-End Verification Locally

```bash
python scripts/generate_dummy_pdfs.py
python scripts/smoke_test.py --base-url http://localhost:8000
```

### Compare Baseline vs. Optimized Docker Images

```bash
bash scripts/compare_docker.sh
```

---

## 2. AWS Academy Learner Lab Deployment (`us-east-1`)

### Step A — Export Learner Lab Session Credentials
From AWS Academy Learner Lab (**AWS Details -> AWS CLI**), export your temporary 4-hour credentials (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`) in your workstation shell.

### Step B — Provision Infrastructure with Terraform

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars and set my_ip_cidr to "<YOUR_PUBLIC_IP>/32"

terraform init
terraform plan -var-file=terraform.tfvars
terraform apply -var-file=terraform.tfvars
```

Record the outputs: `ec2_public_ip`, `s3_bucket_name`, `ebs_volume_id`, and `app_url`.

*(To test Terraform against local Floci instead of real AWS, copy `floci.tfvars.example` to `floci.tfvars` and run `terraform plan -var-file=floci.tfvars`.)*

### Step C — Deploy on EC2 via Idempotent Bootstrap

Connect to the instance in either of two ways:
- **Browser (as in the labs):** EC2 console → select `examvault-ec2` → **Connect** → **EC2 Instance Connect** → user `ubuntu` → **Connect**. Terraform allows AWS's Instance Connect range (`18.206.107.24/29`) on port 22 for this.
- **SSH** with your Learner Lab `vockey` key (`labsuser.pem`), from the IP you set in `my_ip_cidr`:

```bash
ssh -i labsuser.pem ubuntu@<EC2_PUBLIC_IP>
git clone <YOUR_REPO_URL> examvault
cd examvault
cp .env.example .env
```

Edit `.env` on EC2:
- Set `S3_BUCKET_NAME` to Terraform's `s3_bucket_name` output.
- Generate a strong `SESSION_SECRET` (at least 32 characters) and `POSTGRES_PASSWORD`:
  `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
  **The app refuses to start in production while either one is still a placeholder**, because the placeholder secret is public in this repo and would let anyone forge a reviewer login.
- To get demo accounts on EC2, set your own `DEMO_STUDENT1_PASSWORD`, `DEMO_STUDENT2_PASSWORD` and `DEMO_REVIEWER1_PASSWORD`. Accounts left on the public default passwords are skipped.
- Keep `PGDATA_PATH=/mnt/ebs/pgdata` and leave `AWS_ENDPOINT_URL`, `AWS_PUBLIC_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, and `AWS_SECRET_ACCESS_KEY` **unset** so `boto3` authenticates via EC2's `LabInstanceProfile` (`LabRole`).

Run the idempotent bootstrap script:

```bash
chmod +x scripts/ec2_bootstrap.sh
./scripts/ec2_bootstrap.sh
```

Verify live deployment from your workstation:

```bash
python3 scripts/smoke_test.py --base-url "http://<EC2_PUBLIC_IP>"   --student-password '<DEMO_STUDENT1_PASSWORD>' --reviewer-password '<DEMO_REVIEWER1_PASSWORD>'
```

### Step D — Recovering After a 4-Hour Learner Lab Stop
Learner Lab stops EC2 instances every 4 hours and assigns a new dynamic Public IPv4 when restarted:
1. Start the Lab and restart the EC2 instance in the AWS Console (or via AWS CLI).
2. Find the new IP via `./scripts/aws_ops.sh status`.
3. Wait ~15 seconds for `/etc/fstab` (`/mnt/ebs`) and Docker `restart: unless-stopped` to resume automatically—or SSH in and re-run `./scripts/ec2_bootstrap.sh` safely.

---

## 3. Team Deliverables & Teardown

- **T1–T8 Live Verification Runbook:** `docs/verification_T1_T8.md`
- **IAM & RBAC Matrix:** `docs/iam_matrix.md`
- **Architecture Decision Records (ADRs):** `docs/decisions.md`
- **Security notes:** the session cookie is `SameSite=Lax`, and form POSTs from other websites are rejected (Origin check). `/health` never returns internal error details. Set `SESSION_COOKIE_SECURE=true` only if you later add HTTPS.
- **Safe Teardown Order (Versioned S3 -> Snapshots -> Terraform Destroy):** `docs/cleanup_checklist.md`
