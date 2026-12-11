#!/usr/bin/env bash
# =============================================================================
# ExamVault AWS CLI Operations & Verification Script (CSE363)
#
# Subcommands:
#   status               Inspect EC2 state, dynamic Public IPv4, EBS, and S3 bucket
#   snapshot             Create a tagged EBS snapshot of the 5 GB PostgreSQL volume
#   versions <s3_key>    List all S3 object versions for a specific immutable s3_key
#   iam-deny-test        Prove Learner Lab least-privilege boundary (expected AccessDenied)
#   cleanup-check        Verify zero lingering billable AWS resources after teardown
#
# Resource IDs are resolved automatically from infra/terraform outputs when
# available, or can be supplied via environment variables:
#   AWS_REGION, EC2_INSTANCE_ID, EBS_VOLUME_ID, S3_BUCKET_NAME
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
TF_DIR="${REPO_ROOT}/infra/terraform"
AWS_REGION="${AWS_REGION:-us-east-1}"

tf_output_or_empty() {
  local name="$1"
  if command -v terraform >/dev/null 2>&1 && [[ -d "${TF_DIR}" ]]; then
    terraform -chdir="${TF_DIR}" output -raw "${name}" 2>/dev/null || true
  fi
}

resolve_ids() {
  EC2_INSTANCE_ID="${EC2_INSTANCE_ID:-$(tf_output_or_empty ec2_instance_id)}"
  EBS_VOLUME_ID="${EBS_VOLUME_ID:-$(tf_output_or_empty ebs_volume_id)}"
  S3_BUCKET_NAME="${S3_BUCKET_NAME:-$(tf_output_or_empty s3_bucket_name)}"
}

require_aws_cli() {
  if ! command -v aws >/dev/null 2>&1; then
    echo "ERROR: aws CLI is not installed or not in PATH." >&2
    exit 1
  fi
}

cmd_status() {
  resolve_ids
  echo "=== Caller Identity ==="
  aws sts get-caller-identity --region "${AWS_REGION}"

  echo ""
  echo "=== EC2 Instance Status ==="
  if [[ -n "${EC2_INSTANCE_ID}" ]]; then
    aws ec2 describe-instances \
      --region "${AWS_REGION}" \
      --instance-ids "${EC2_INSTANCE_ID}" \
      --query 'Reservations[0].Instances[0].{InstanceId:InstanceId,State:State.Name,Type:InstanceType,PublicIP:PublicIpAddress,PrivateIP:PrivateIpAddress,AZ:Placement.AvailabilityZone,Profile:IamInstanceProfile.Arn}' \
      --output table
  else
    aws ec2 describe-instances \
      --region "${AWS_REGION}" \
      --filters "Name=tag:Project,Values=ExamVault" \
      --query 'Reservations[].Instances[].{InstanceId:InstanceId,State:State.Name,Type:InstanceType,PublicIP:PublicIpAddress,AZ:Placement.AvailabilityZone}' \
      --output table
  fi

  echo ""
  echo "=== Dedicated EBS Volume ==="
  if [[ -n "${EBS_VOLUME_ID}" ]]; then
    aws ec2 describe-volumes \
      --region "${AWS_REGION}" \
      --volume-ids "${EBS_VOLUME_ID}" \
      --query 'Volumes[0].{VolumeId:VolumeId,SizeGiB:Size,Type:VolumeType,State:State,AZ:AvailabilityZone,AttachedTo:Attachments[0].InstanceId,Device:Attachments[0].Device}' \
      --output table
  else
    echo "EBS_VOLUME_ID not set (run from Terraform state or export EBS_VOLUME_ID)."
  fi

  echo ""
  echo "=== Private S3 Bucket Versioning & Public Access Block ==="
  if [[ -n "${S3_BUCKET_NAME}" ]]; then
    echo "Bucket: ${S3_BUCKET_NAME}"
    aws s3api get-bucket-versioning --region "${AWS_REGION}" --bucket "${S3_BUCKET_NAME}"
    aws s3api get-public-access-block --region "${AWS_REGION}" --bucket "${S3_BUCKET_NAME}"
  else
    echo "S3_BUCKET_NAME not set (run from Terraform state or export S3_BUCKET_NAME)."
  fi
}

cmd_snapshot() {
  resolve_ids
  if [[ -z "${EBS_VOLUME_ID}" ]]; then
    echo "ERROR: EBS_VOLUME_ID is required (export EBS_VOLUME_ID=vol-... or run after terraform apply)." >&2
    exit 1
  fi

  local ts snap_name
  ts="$(date -u +%Y%m%d-%H%M%SZ)"
  snap_name="examvault-pgdata-snapshot-${ts}"

  echo "Creating tagged EBS snapshot of ${EBS_VOLUME_ID} (${snap_name})..."
  aws ec2 create-snapshot \
    --region "${AWS_REGION}" \
    --volume-id "${EBS_VOLUME_ID}" \
    --description "ExamVault PostgreSQL backup (${ts})" \
    --tag-specifications "ResourceType=snapshot,Tags=[{Key=Name,Value=${snap_name}},{Key=Project,Value=ExamVault},{Key=Course,Value=CSE363}]" \
    --query '{SnapshotId:SnapshotId,VolumeId:VolumeId,State:State,StartTime:StartTime}' \
    --output table
}

cmd_versions() {
  resolve_ids
  local s3_key="${1:-}"
  if [[ -z "${s3_key}" ]]; then
    echo "Usage: $0 versions <s3_key>   (example: $0 versions exams/1/document.pdf)" >&2
    exit 1
  fi
  if [[ -z "${S3_BUCKET_NAME}" ]]; then
    echo "ERROR: S3_BUCKET_NAME is required (export S3_BUCKET_NAME=... or run after terraform apply)." >&2
    exit 1
  fi

  echo "Listing S3 object versions for s3://${S3_BUCKET_NAME}/${s3_key} ..."
  aws s3api list-object-versions \
    --region "${AWS_REGION}" \
    --bucket "${S3_BUCKET_NAME}" \
    --prefix "${s3_key}" \
    --query 'Versions[].{Key:Key,VersionId:VersionId,IsLatest:IsLatest,Size:Size,LastModified:LastModified}' \
    --output table
}

cmd_iam_deny_test() {
  echo "Running intentional denied IAM action to verify Learner Lab least-privilege boundary..."
  echo "Command: aws iam create-user --user-name examvault-deny-test"
  set +e
  output="$(aws iam create-user --user-name examvault-deny-test --region "${AWS_REGION}" 2>&1)"
  code=$?
  set -e

  echo "${output}"
  if [[ "${code}" -ne 0 ]] && echo "${output}" | grep -qiE "AccessDenied|Unauthorized|not authorized"; then
    echo ""
    echo "PASS: IAM CreateUser was denied as expected under AWS Academy Learner Lab boundaries."
    return 0
  elif [[ "${code}" -eq 0 ]]; then
    echo ""
    echo "WARNING: IAM CreateUser unexpectedly succeeded! Cleaning up test user immediately..."
    aws iam delete-user --user-name examvault-deny-test --region "${AWS_REGION}" || true
    return 1
  else
    echo ""
    echo "Command failed with exit code ${code}; inspect output above to confirm boundary enforcement."
    return "${code}"
  fi
}

cmd_cleanup_check() {
  echo "=== Checking Remaining ExamVault Resources in ${AWS_REGION} ==="

  echo ""
  echo "1. ExamVault EC2 Instances (non-terminated):"
  aws ec2 describe-instances \
    --region "${AWS_REGION}" \
    --filters "Name=tag:Project,Values=ExamVault" "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[].Instances[].{InstanceId:InstanceId,State:State.Name}' \
    --output table

  echo ""
  echo "2. ExamVault EBS Volumes:"
  aws ec2 describe-volumes \
    --region "${AWS_REGION}" \
    --filters "Name=tag:Project,Values=ExamVault" \
    --query 'Volumes[].{VolumeId:VolumeId,State:State,SizeGiB:Size}' \
    --output table

  echo ""
  echo "3. ExamVault EBS Snapshots:"
  aws ec2 describe-snapshots \
    --region "${AWS_REGION}" \
    --owner-ids self \
    --filters "Name=tag:Project,Values=ExamVault" \
    --query 'Snapshots[].{SnapshotId:SnapshotId,State:State,VolumeSize:VolumeSize,StartTime:StartTime}' \
    --output table

  echo ""
  echo "4. Elastic IPs (should be empty):"
  aws ec2 describe-addresses \
    --region "${AWS_REGION}" \
    --query 'Addresses[].{PublicIp:PublicIp,AllocationId:AllocationId}' \
    --output table

  echo ""
  echo "5. S3 Buckets matching 'examvault':"
  aws s3api list-buckets \
    --query 'Buckets[?contains(Name, `examvault`)].Name' \
    --output table
}

usage() {
  cat <<EOF
Usage: $(basename "$0") <subcommand> [args]

Subcommands:
  status               Inspect EC2 state, dynamic Public IPv4, EBS volume, and S3 bucket
  snapshot             Create a tagged EBS snapshot of the 5 GB PostgreSQL volume
  versions <s3_key>    List S3 object versions for a specific s3_key
  iam-deny-test        Execute intentional denied IAM CreateUser call (proves LabRole guardrail)
  cleanup-check        Verify zero lingering EC2, EBS, Snapshot, EIP, or S3 resources
EOF
}

main() {
  require_aws_cli
  local subcmd="${1:-}"
  shift || true

  case "${subcmd}" in
    status)        cmd_status "$@" ;;
    snapshot)      cmd_snapshot "$@" ;;
    versions)      cmd_versions "$@" ;;
    iam-deny-test) cmd_iam_deny_test "$@" ;;
    cleanup-check) cmd_cleanup_check "$@" ;;
    *)             usage; exit 1 ;;
  esac
}

main "$@"
