#!/usr/bin/env bash
# =============================================================================
# ExamVault EC2 Bootstrap Script (Ubuntu 22.04 LTS / Amazon Linux 2023)
#
# Idempotent: safe to re-run after AWS Academy Learner Lab 4-hour EC2 stops.
# Responsibilities:
#   1. Install Docker Engine + Docker Compose plugin if absent.
#   2. Dynamically detect the attached 5 GB non-root EBS volume (Nitro nvme*
#      or Xen xvd*), format as ext4 ONLY if unformatted, mount at /mnt/ebs,
#      and persist by UUID in /etc/fstab.
#   3. Prepare /mnt/ebs/pgdata (keeping PostgreSQL data separate from lost+found).
#   4. Build and start the production Docker Compose stack.
# =============================================================================
set -euo pipefail

MOUNT_POINT="/mnt/ebs"
PGDATA_DIR="${MOUNT_POINT}/pgdata"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

log() {
  printf '[ec2_bootstrap] %s\n' "$*"
}

require_sudo() {
  if [[ "${EUID}" -eq 0 ]]; then
    SUDO=""
  else
    SUDO="sudo"
  fi
}

install_docker() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    log "Docker and Docker Compose plugin are already installed."
  else
    log "Installing Docker Engine and Docker Compose plugin..."
    if command -v apt-get >/dev/null 2>&1; then
      ${SUDO} apt-get update -y
      ${SUDO} apt-get install -y ca-certificates curl gnupg lsb-release
      ${SUDO} install -m 0755 -d /etc/apt/keyrings
      if [[ ! -f /etc/apt/keyrings/docker.asc ]]; then
        curl -fsSL https://download.docker.com/linux/ubuntu/gpg | ${SUDO} tee /etc/apt/keyrings/docker.asc >/dev/null
        ${SUDO} chmod a+r /etc/apt/keyrings/docker.asc
      fi
      # shellcheck disable=SC1091
      source /etc/os-release
      echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
        | ${SUDO} tee /etc/apt/sources.list.d/docker.list >/dev/null
      ${SUDO} apt-get update -y
      ${SUDO} apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    elif command -v dnf >/dev/null 2>&1; then
      ${SUDO} dnf update -y
      ${SUDO} dnf install -y docker
      if ! docker compose version >/dev/null 2>&1; then
        COMPOSE_ARCH="$(uname -m)"
        ${SUDO} mkdir -p /usr/local/lib/docker/cli-plugins
        ${SUDO} curl -SL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-${COMPOSE_ARCH}" \
          -o /usr/local/lib/docker/cli-plugins/docker-compose
        ${SUDO} chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
      fi
    else
      log "ERROR: Unsupported Linux distribution (expected Ubuntu apt-get or AL2023 dnf)."
      exit 1
    fi
  fi

  ${SUDO} systemctl enable --now docker
  local current_user="${USER:-$(id -un)}"
  if [[ -n "${SUDO}" ]] && ! id -nG "${current_user}" | grep -qw docker; then
    ${SUDO} usermod -aG docker "${current_user}" || true
  fi
}

detect_ebs_device() {
  local root_source root_disk dev_name dev_type dev_size_bytes
  root_source="$(findmnt -n -o SOURCE /)"
  root_disk="$(lsblk -no PKNAME "${root_source}" 2>/dev/null | head -n 1 || true)"
  if [[ -z "${root_disk}" ]]; then
    root_disk="$(basename "${root_source}")"
  fi

  # Prefer an attached non-root disk sized ~5 GB (between 4 GiB and 6 GiB).
  while read -r dev_name dev_type dev_size_bytes; do
    if [[ "${dev_type}" == "disk" && "${dev_name}" != "${root_disk}" ]]; then
      if (( dev_size_bytes >= 4000000000 && dev_size_bytes <= 6500000000 )); then
        echo "/dev/${dev_name}"
        return 0
      fi
    fi
  done < <(lsblk -dn -b -o NAME,TYPE,SIZE)

  # Fallback: first non-root disk if volume was resized during a restore drill.
  while read -r dev_name dev_type dev_size_bytes; do
    if [[ "${dev_type}" == "disk" && "${dev_name}" != "${root_disk}" ]]; then
      echo "/dev/${dev_name}"
      return 0
    fi
  done < <(lsblk -dn -b -o NAME,TYPE,SIZE)

  return 1
}

configure_ebs_storage() {
  local ebs_dev uuid
  if ! ebs_dev="$(detect_ebs_device)"; then
    log "ERROR: No non-root EBS block device found. Verify aws_volume_attachment in Terraform."
    lsblk
    exit 1
  fi

  log "Detected dedicated EBS block device: ${ebs_dev}"

  if ! ${SUDO} blkid "${ebs_dev}" >/dev/null 2>&1; then
    log "Device ${ebs_dev} is unformatted; creating ext4 filesystem..."
    ${SUDO} mkfs.ext4 -L examvault-ebs "${ebs_dev}"
  else
    log "Device ${ebs_dev} already has a filesystem (preserving existing data)."
  fi

  ${SUDO} mkdir -p "${MOUNT_POINT}"

  if ! mountpoint -q "${MOUNT_POINT}"; then
    log "Mounting ${ebs_dev} at ${MOUNT_POINT}..."
    ${SUDO} mount "${ebs_dev}" "${MOUNT_POINT}"
  else
    log "${MOUNT_POINT} is already mounted."
  fi

  uuid="$(${SUDO} blkid -s UUID -o value "${ebs_dev}")"
  if [[ -n "${uuid}" ]]; then
    if ! grep -q "UUID=${uuid}" /etc/fstab && ! grep -q "[[:space:]]${MOUNT_POINT}[[:space:]]" /etc/fstab; then
      log "Persisting UUID=${uuid} mount in /etc/fstab..."
      echo "UUID=${uuid}  ${MOUNT_POINT}  ext4  defaults,nofail  0  2" | ${SUDO} tee -a /etc/fstab >/dev/null
    else
      log "/etc/fstab already contains an entry for ${MOUNT_POINT}."
    fi
  fi

  # Subdirectory prevents PostgreSQL initdb from colliding with ext4 lost+found.
  ${SUDO} mkdir -p "${PGDATA_DIR}"
  ${SUDO} chmod 700 "${PGDATA_DIR}"
  log "Prepared PostgreSQL persistent directory at ${PGDATA_DIR}."
}

start_stack() {
  cd "${REPO_ROOT}"

  if [[ ! -f "${REPO_ROOT}/.env" ]]; then
    log "ERROR: ${REPO_ROOT}/.env not found."
    log "Create it first: cp .env.example .env && nano .env"
    log "Set S3_BUCKET_NAME (from terraform output), SESSION_SECRET, and POSTGRES_PASSWORD."
    exit 1
  fi

  log "Starting ExamVault production stack with PGDATA_PATH=${PGDATA_DIR}..."
  # Pass PGDATA_PATH explicitly: `sudo` drops exported variables, and without it
  # PostgreSQL would silently write to ./pgdata on the root disk instead of EBS.
  if ${SUDO} env PGDATA_PATH="${PGDATA_DIR}" docker compose -f compose.yaml up -d --build; then
    log "Stack is starting. Checking container status..."
    ${SUDO} env PGDATA_PATH="${PGDATA_DIR}" docker compose -f compose.yaml ps
  else
    log "ERROR: docker compose up failed."
    exit 1
  fi

  log "Waiting for /health on localhost:80..."
  for _ in $(seq 1 20); do
    if curl -fsS http://127.0.0.1/health 2>/dev/null; then
      echo ""
      log "ExamVault is healthy and ready."
      return 0
    fi
    sleep 2
  done

  log "WARNING: Health endpoint did not respond within 40s. Inspect logs with: sudo docker compose logs -f"
}

main() {
  require_sudo
  install_docker
  configure_ebs_storage
  export PGDATA_PATH="${PGDATA_DIR}"
  start_stack
}

main "$@"
