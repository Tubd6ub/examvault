# ExamVault IAM & Access Control Matrix (`LabRole` / `LabInstanceProfile`)

## AWS Academy Learner Lab Constraints

AWS Academy Learner Lab accounts enforce strict IAM guardrails:
- Students and Terraform **cannot** call `iam:CreateRole`, `iam:CreateUser`, `iam:CreatePolicy`, or `iam:AttachRolePolicy`.
- Therefore, `infra/terraform/main.tf` declares **zero `aws_iam_*` resources** and attaches the pre-existing `LabInstanceProfile` (backed by `LabRole`) directly to the ExamVault `t3.micro` EC2 instance.
- Inside the running `api` container on EC2, `boto3` retrieves short-lived credentials automatically from EC2 IMDSv2 (`169.254.169.254`) using `http_put_response_hop_limit = 2` (required so requests traversing the Docker bridge network succeed).
- **Zero** static AWS access keys or secret keys are stored in Git, Docker images, or EC2 `.env` files.

---

## Identity & Action Matrix

| Principal | AWS Service / Resource | Action(s) | Expected Outcome | Verification Method | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `LabInstanceProfile` (`LabRole`) on EC2 | Amazon S3 (`examvault-*` private bucket) | `s3:PutObject`, `s3:GetObject`, `s3:ListBucket`, `s3:ListBucketVersions`, `s3:GetObjectVersion` | **Allowed** | App upload, revision, version history, and presigned URL download (T1/T3) | Pending |
| `LabRole` (Operator CLI / Terraform session) | Amazon EC2 / VPC / EBS | `ec2:CreateVpc`, `ec2:RunInstances`, `ec2:CreateVolume`, `ec2:CreateSnapshot`, `ec2:Describe*` | **Allowed** | `terraform apply` and `./scripts/aws_ops.sh status` / `snapshot` (T4/T7) | Pending |
| `LabRole` (Operator CLI / Terraform session) | Amazon S3 | `s3:CreateBucket`, `s3:PutBucketPublicAccessBlock`, `s3:PutBucketVersioning`, `s3:ListObjectVersions` | **Allowed** | `terraform apply` and `./scripts/aws_ops.sh versions` (T3) | Pending |
| `LabRole` (Operator CLI / Terraform session) | AWS IAM | `iam:CreateUser` (`examvault-deny-test`) | **Denied (`AccessDenied`)** | `./scripts/aws_ops.sh iam-deny-test` (T6) | Pending |
| `LabRole` (Operator CLI / Terraform session) | AWS IAM | `iam:CreateRole`, `iam:CreatePolicy` | **Denied (`AccessDenied`)** | Learner Lab SCP / boundary; verified by zero `aws_iam_*` resources in Terraform | Pending |
| Unauthenticated Internet User | Amazon S3 (direct bucket/object URL) | `GET https://<bucket>.s3.us-east-1.amazonaws.com/exams/1/document.pdf` | **Denied (`403 Forbidden`)** | S3 Block Public Access (all 4 flags `true`) verified via `curl -I` (T3) | Pending |
| Unauthenticated Internet User | EC2 Security Group (`TCP 5432`) | TCP connect to `<EC2_PUBLIC_IP>:5432` | **Blocked (Timeout)** | Omitted from Security Group AND omitted from `compose.yaml` `ports:` (T5) | Pending |
| ExamVault `student` User (App RBAC) | ExamVault `/review`, `/review/{id}`, `/exams/{id}/revise` | `GET` / `POST` reviewer routes | **Denied (`403 Forbidden`)** | Server-side role check in `app/services/exam_service.py` verified by `smoke_test.py` (T1) | Pending |
| ExamVault `student` User (App RBAC) | ExamVault `/exams/{id}/download` | Download `Verified` exam or own submission | **Allowed (`302` -> 120s Presigned URL)** | Verified by `smoke_test.py` (T1) | Pending |
| ExamVault `student` User (App RBAC) | ExamVault `/exams/{id}/download` | Download another student's `Pending`/`Rejected` exam | **Denied (`403 Forbidden`)** | Server-side check `_ensure_can_read_exam()` | Pending |
| ExamVault `reviewer` User (App RBAC) | ExamVault `/review`, `/review/{id}`, `/exams/{id}/revise`, `/exams/{id}/versions` | Preview, edit metadata, verify/reject, revise PDF | **Allowed** | Verified by `smoke_test.py` (T1) | Pending |

---

## Live IAM Boundary Evidence Log

Capture the live CLI output from T6 below:

```text
$ ./scripts/aws_ops.sh iam-deny-test
[Paste AccessDenied output and timestamp here]
```
