# ExamVault Verification Checklist (T1–T8)

Use this checklist to execute and capture live AWS Academy Learner Lab (`us-east-1`) evidence for our CSE363 final deliverable. Fill in the **Status**, **Owner**, **Timestamp (UTC)**, and **Evidence / Output** fields as each team member completes a test.

---

## Summary Tracker

| Test ID | Verification Area | Owner | Status | Timestamp (UTC) | Evidence Link / Artifact |
| :--- | :--- | :--- | :--- | :--- | :--- |
| T1 | End-to-End Application CRUD & RBAC | TBD | Pending | - | - |
| T2 | PostgreSQL Persistence Across Restart & EC2 Stop | TBD | Pending | - | - |
| T3 | Private S3 Block Public Access & Object Versioning | TBD | Pending | - | - |
| T4 | Amazon EBS Snapshot & Restore Drill | TBD | Pending | - | - |
| T5 | Security Group & Network Isolation (80 Open, 5432 Blocked) | TBD | Pending | - | - |
| T6 | IAM Least-Privilege & Learner Lab Deny Boundary | TBD | Pending | - | - |
| T7 | AWS CLI Automation & Docker Image Optimization | TBD | Pending | - | - |
| T8 | Container Failure & 4-Hour Learner Lab Recovery Drill | TBD | Pending | - | - |

---

## T1 — End-to-End Application CRUD, Presigned Downloads & RBAC

**Objective:** Prove submit, metadata reconciliation, revision, search, controlled presigned URL download, and server-side RBAC enforcement (`403`) on live AWS EC2.

**Steps:**
1. Generate synthetic PDFs locally (if not present):
   ```bash
   python3 scripts/generate_dummy_pdfs.py
   ```
2. Run the automated smoke test against the live EC2 Public IPv4:
   ```bash
   python3 scripts/smoke_test.py --base-url "http://<EC2_PUBLIC_IP>"
   ```
3. Verify visually in a browser:
   - Sign in as `student1` / `StudentPass123!` and confirm `/review` returns HTTP `403`.
   - Submit `sample_pdfs/cse363_quiz1_exam.pdf` and verify it appears in `/my-submissions` as `Pending`.
   - Sign in as `reviewer1` / `ReviewerPass123!`, open `/review`, preview the PDF inline, change `Quiz 1 -> Quiz 2`, add a `reviewer_note`, and mark `Verified`.
   - Confirm the exam appears on `/` (Verified Archive) and downloads with the renamed filename.

**Expected Result:** Every check in `smoke_test.py` prints `PASS` and ends with `ALL EXAMVAULT SMOKE TESTS PASSED.`

**Live Evidence (paste CLI output / screenshot path):**
```text
[Paste T1 output here]
```

---

## T2 — PostgreSQL Persistence Across Container Recreation & EC2 Stop/Start

**Objective:** Prove PostgreSQL data on the dedicated 5 GB `gp3` EBS volume (`/mnt/ebs/pgdata`) survives container teardown and EC2 stop/start cycles.

**Steps (on EC2 via SSH):**
1. Verify EBS mount and row count before restart:
   ```bash
   df -h /mnt/ebs
   sudo docker compose exec db psql -U examvault -d examvault -c "SELECT id, course_code, exam_type, status FROM exams;"
   ```
2. Recreate all containers (without deleting `/mnt/ebs/pgdata`):
   ```bash
   sudo docker compose down
   PGDATA_PATH=/mnt/ebs/pgdata sudo docker compose up -d
   ```
3. Re-query PostgreSQL and verify all rows persist identically:
   ```bash
   sudo docker compose exec db psql -U examvault -d examvault -c "SELECT id, course_code, exam_type, status FROM exams;"
   ```
4. Stop and start the EC2 instance in AWS Console (simulating a 4-hour Learner Lab timeout), SSH to the new dynamic Public IPv4, verify `/mnt/ebs` auto-mounted via `/etc/fstab` UUID, and confirm `/health` and rows remain intact.

**Live Evidence:**
```text
[Paste T2 df -h, psql before/after, and post-reboot output here]
```

---

## T3 — Private Amazon S3 (Block Public Access) & Object Versioning

**Objective:** Prove direct anonymous S3 URLs fail (`403 AccessDenied`), while authenticated users download via short-lived presigned URLs and S3 retains previous versions on PDF revision.

> **Run T3 on real AWS, not on local Floci.** Floci stores the Block Public Access settings but does not enforce them: locally, an anonymous `curl` of an object returns `200`. Only real Amazon S3 returns the `403` this test needs as evidence.

**Steps:**
1. Verify Block Public Access and Versioning via AWS CLI:
   ```bash
   ./scripts/aws_ops.sh status
   ```
2. Attempt an unauthenticated direct HTTP request to an uploaded object (replace `<BUCKET>` and `<EXAM_ID>`):
   ```bash
   curl -I "https://<BUCKET>.s3.us-east-1.amazonaws.com/exams/<EXAM_ID>/document.pdf"
   ```
   **Expected:** `HTTP/1.1 403 Forbidden`.
3. Upload a revised PDF (`cse363_quiz1_solution_v2.pdf`) as `reviewer1` on `/exams/<EXAM_ID>/versions`.
4. List object versions via AWS CLI:
   ```bash
   ./scripts/aws_ops.sh versions "exams/<EXAM_ID>/document.pdf"
   ```
   **Expected:** Two distinct `VersionId` records under the exact same `s3_key` (`IsLatest: True` and `IsLatest: False`).
5. Download both versions via the ExamVault Version History UI and confirm distinct contents.

**Live Evidence:**
```text
[Paste T3 curl 403 and list-object-versions output here]
```

---

## T4 — Amazon EBS Snapshot & Restore Drill

**Objective:** Prove point-in-time backup and recovery of PostgreSQL data using Amazon EBS Snapshots.

**Steps:**
1. Create a tagged snapshot of the 5 GB EBS volume:
   ```bash
   ./scripts/aws_ops.sh snapshot
   ```
2. Wait for snapshot completion:
   ```bash
   aws ec2 wait snapshot-completed --snapshot-ids <SNAPSHOT_ID> --region us-east-1
   ```
3. Create a test restore volume from `<SNAPSHOT_ID>` in the same Availability Zone (`us-east-1a`):
   ```bash
   aws ec2 create-volume --region us-east-1 --availability-zone us-east-1a --volume-type gp3 --snapshot-id <SNAPSHOT_ID> --tag-specifications 'ResourceType=volume,Tags=[{Key=Name,Value=examvault-restore-drill},{Key=Project,Value=ExamVault}]'
   ```
4. Attach the restored volume temporarily to EC2 (e.g., `/dev/sdg`), mount read-only at `/mnt/ebs-restore`, and confirm `pgdata/PG_VERSION` and database files exist:
   ```bash
   sudo mkdir -p /mnt/ebs-restore
   sudo mount -o ro,nouuid /dev/<RESTORE_DEV> /mnt/ebs-restore
   ls -la /mnt/ebs-restore/pgdata
   sudo umount /mnt/ebs-restore
   ```
5. Detach and delete the temporary restore volume immediately after capturing evidence so no extra EBS storage lingers.

**Live Evidence:**
```text
[Paste T4 snapshot ID, restore verification, and cleanup output here]
```

---

## T5 — Network Security & Port Isolation (TCP 80 Open, TCP 5432 Blocked)

**Objective:** Prove HTTP `80` is reachable publicly, SSH `22` is restricted to `my_ip_cidr`, PostgreSQL `5432` is completely unreachable from the internet, and the Private Subnet (`10.10.2.0/24`) has no route to IGW or NAT Gateway.

**Steps (from external workstation):**
1. Confirm TCP `80` responds:
   ```bash
   curl -fsS "http://<EC2_PUBLIC_IP>/health"
   ```
2. Confirm TCP `5432` is filtered/blocked (timeout or connection refused):
   ```bash
   nc -zv -w 3 <EC2_PUBLIC_IP> 5432
   ```
3. Confirm `db` publishes zero host ports on EC2:
   ```bash
   sudo docker compose ps
   ```
4. Inspect VPC Route Tables (Public RT has `0.0.0.0/0 -> igw-...`; Private RT has local `10.10.0.0/16` route ONLY):
   ```bash
   aws ec2 describe-route-tables --region us-east-1 --filters "Name=tag:Project,Values=ExamVault" --query 'RouteTables[].{Name:Tags[?Key==`Name`]|[0].Value,Routes:Routes}' --output json
   ```

**Live Evidence:**
```text
[Paste T5 curl /health, nc 5432 timeout, and route table JSON here]
```

---

## T6 — IAM Least-Privilege & Learner Lab Deny Boundary

**Objective:** Prove EC2 authenticates to S3 exclusively via `LabInstanceProfile` (`LabRole`) with zero hard-coded AWS keys, and verify Learner Lab denies IAM escalation.

**Steps:**
1. Confirm zero static AWS credentials inside the running `api` container on EC2:
   ```bash
   sudo docker compose exec api env | grep -i AWS || true
   ```
   **Expected:** Only `AWS_REGION=us-east-1` (NO `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY`).
2. Confirm EC2 identity profile via AWS CLI / IMDSv2:
   ```bash
   TOKEN=$(curl -s -X PUT "http://169.254.169.254/latest/api/token" -H "X-aws-ec2-metadata-token-ttl-seconds: 60")
   curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/iam/security-credentials/
   ```
   **Expected:** `LabRole`.
3. Execute the intentional denied IAM command:
   ```bash
   ./scripts/aws_ops.sh iam-deny-test
   ```
   **Expected:** `AccessDenied` on `iam:CreateUser` and `PASS` output.

**Live Evidence:**
```text
[Paste T6 env check, IMDSv2 LabRole check, and iam-deny-test output here]
```

---

## T7 — AWS CLI Automation & Docker Optimization Comparison

**Objective:** Record baseline vs. optimized Docker image metrics and confirm reusable AWS CLI script operation.

**Steps:**
1. Run the Docker optimization comparison:
   ```bash
   ./scripts/compare_docker.sh
   ```
2. Run AWS CLI status check:
   ```bash
   ./scripts/aws_ops.sh status
   ```

**Live Evidence:**
```text
[Paste T7 compare_docker.sh comparison table and aws_ops.sh status output here]
```

---

## T8 — Failure Recovery Drill

**Objective:** Verify automatic container recovery after forced termination and repeatable stack recovery after a 4-hour Learner Lab EC2 stop/start.

**Steps (on EC2):**
1. Simulate an unexpected `api` crash:
   ```bash
   sudo docker kill $(sudo docker compose ps -q api)
   sleep 6
   sudo docker compose ps
   curl -fsS http://127.0.0.1/health
   ```
   **Expected:** Docker restarts `api` automatically (`restart: unless-stopped`) and `/health` returns `200 OK` with `db: connected`.
2. Re-run `./scripts/ec2_bootstrap.sh` on the running EC2 instance to verify full idempotency (Docker not reinstalled, EBS not reformatted, data preserved, containers healthy).

**Live Evidence:**
```text
[Paste T8 docker kill recovery and idempotent ec2_bootstrap.sh output here]
```
