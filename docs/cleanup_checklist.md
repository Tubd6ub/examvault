# ExamVault AWS Teardown & Cleanup Checklist

Follow this **exact order** when tearing down AWS Academy Learner Lab resources after capturing all T1–T8 evidence. Skipping Step 1 causes `terraform destroy` to fail because Amazon S3 refuses to delete a non-empty versioned bucket.

---

## Pre-Teardown Confirmation
- [ ] All T1–T8 screenshots and CLI outputs saved in `docs/verification_T1_T8.md` and `docs/iam_matrix.md`.
- [ ] Docker optimization comparison output recorded from `./scripts/compare_docker.sh`.
- [ ] Temporary AWS Learner Lab credentials refreshed and exported in your terminal.

---

## Step 1 — Empty All S3 Object Versions and Delete Markers

Resolve the bucket name from Terraform (or set manually):

```bash
export AWS_REGION=us-east-1
export S3_BUCKET_NAME="$(terraform -chdir=infra/terraform output -raw s3_bucket_name)"
echo "Emptying versioned bucket: ${S3_BUCKET_NAME}"
```

Delete every object version and delete marker in the bucket:

```bash
python3 - <<'PY'
import os, boto3

bucket = os.environ["S3_BUCKET_NAME"]
s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"))
paginator = s3.get_paginator("list_object_versions")

deleted = 0
for page in paginator.paginate(Bucket=bucket):
    batch = []
    for item in page.get("Versions", []) + page.get("DeleteMarkers", []):
        batch.append({"Key": item["Key"], "VersionId": item["VersionId"]})
    if batch:
        s3.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
        deleted += len(batch)

print(f"Removed {deleted} versioned objects/delete markers from {bucket}.")
PY
```

- [ ] Confirmed zero remaining object versions and delete markers (`aws s3api list-object-versions --bucket "$S3_BUCKET_NAME"` returns empty/null).

---

## Step 2 — Delete Any Manual EBS Snapshots & Restore Volumes (from T4)

List and delete ExamVault snapshots (not managed by Terraform):

```bash
aws ec2 describe-snapshots \
  --region us-east-1 \
  --owner-ids self \
  --filters "Name=tag:Project,Values=ExamVault" \
  --query 'Snapshots[].SnapshotId' \
  --output text
```

For each `<SNAPSHOT_ID>` printed above:

```bash
aws ec2 delete-snapshot --region us-east-1 --snapshot-id <SNAPSHOT_ID>
```

Verify no temporary T4 restore EBS volume remains:

```bash
aws ec2 describe-volumes \
  --region us-east-1 \
  --filters "Name=tag:Name,Values=examvault-restore-drill" \
  --query 'Volumes[].{VolumeId:VolumeId,State:State}' \
  --output table
```

- [ ] Deleted all manual ExamVault EBS snapshots.
- [ ] Deleted any temporary T4 restore EBS volume.

---

## Step 3 — Destroy Terraform-Managed Infrastructure

Destroy the S3 bucket (now empty), EBS volume, EC2 instance, Security Group, Route Tables, Subnets, Internet Gateway, and VPC:

```bash
cd infra/terraform
terraform destroy -var-file=terraform.tfvars
```

Type `yes` when prompted and verify `Destroy complete!`.

- [ ] `terraform destroy` completed cleanly with zero errors.

---

## Step 4 — Verify Zero Lingering Billable Resources

Run the built-in cleanup verification script:

```bash
./scripts/aws_ops.sh cleanup-check
```

Confirm all five sections report **zero remaining resources**:
- [ ] EC2 Instances (non-terminated): empty
- [ ] ExamVault EBS Volumes: empty
- [ ] ExamVault EBS Snapshots: empty
- [ ] Elastic IPs: empty
- [ ] ExamVault S3 Buckets: empty

---

## Teardown Sign-Off

| Field | Value |
| :--- | :--- |
| Operator | TBD |
| Date / Time (UTC) | TBD |
| `terraform destroy` Result | Pending |
| `aws_ops.sh cleanup-check` Result | Pending |
