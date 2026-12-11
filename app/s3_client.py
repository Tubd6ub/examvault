"""Amazon S3 / Floci client with dual-endpoint SigV4 presigned URL support.

Why two clients?
- Inside Docker Compose (`compose.dev.yaml`), the API reaches Floci via
  `AWS_ENDPOINT_URL=http://floci:4566`.
- A user's browser on the host machine can only reach Floci at
  `AWS_PUBLIC_ENDPOINT_URL=http://localhost:4566`.
- String-replacing `floci` -> `localhost` after signing breaks AWS SigV4 because
  the `Host` header is part of the cryptographic signature.
- Maintaining a dedicated `public_client` bound to `AWS_PUBLIC_ENDPOINT_URL`
  signs presigned URLs directly for `localhost:4566` locally, while leaving both
  env vars unset on AWS EC2 uses standard AWS S3 endpoints and `LabRole` IMDSv2.
"""

from __future__ import annotations

import logging
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import Settings, settings
from app.security import sanitize_display_name
from app.services.exceptions import StorageError

logger = logging.getLogger(__name__)


def _build_s3_client(region: str, endpoint_url: str | None) -> Any:
    """Create a boto3 S3 client configured for either Floci or real AWS S3."""
    if endpoint_url:
        client_config = Config(
            s3={"addressing_style": "path"},
            signature_version="s3v4",
        )
        return boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url,
            config=client_config,
        )

    client_config = Config(signature_version="s3v4")
    return boto3.client(
        "s3",
        region_name=region,
        config=client_config,
    )


class S3StorageClient:
    """Encapsulates all ExamVault object storage operations."""

    def __init__(self, cfg: Settings = settings) -> None:
        self._cfg = cfg
        self.bucket = cfg.s3_bucket_name
        self.internal_client = _build_s3_client(
            region=cfg.aws_region,
            endpoint_url=cfg.aws_endpoint_url,
        )
        public_endpoint = cfg.aws_public_endpoint_url or cfg.aws_endpoint_url
        self.public_client = _build_s3_client(
            region=cfg.aws_region,
            endpoint_url=public_endpoint,
        )

    def upload_pdf(self, s3_key: str, data: bytes) -> str:
        """Upload PDF bytes privately to S3 and return the S3 VersionId."""
        try:
            response = self.internal_client.put_object(
                Bucket=self.bucket,
                Key=s3_key,
                Body=data,
                ContentType="application/pdf",
            )
            return str(response.get("VersionId") or "null")
        except (ClientError, BotoCoreError) as exc:
            logger.exception("S3 upload failed for key=%s", s3_key)
            raise StorageError(f"Failed to upload PDF to S3: {exc}") from exc

    def list_versions(self, s3_key: str) -> list[dict[str, Any]]:
        """List all S3 object versions for a specific immutable s3_key."""
        try:
            response = self.internal_client.list_object_versions(
                Bucket=self.bucket,
                Prefix=s3_key,
            )
        except (ClientError, BotoCoreError) as exc:
            logger.exception("S3 list_object_versions failed for key=%s", s3_key)
            raise StorageError(f"Failed to retrieve S3 version history: {exc}") from exc

        raw_versions = response.get("Versions") or []
        matching = [item for item in raw_versions if item.get("Key") == s3_key]

        versions: list[dict[str, Any]] = []
        for item in matching:
            versions.append(
                {
                    "version_id": str(item.get("VersionId") or "null"),
                    "last_modified": item.get("LastModified"),
                    "size_bytes": int(item.get("Size") or 0),
                    "is_latest": bool(item.get("IsLatest", False)),
                    "etag": str(item.get("ETag") or "").strip('"'),
                }
            )

        versions.sort(
            key=lambda v: (
                v["is_latest"],
                v["last_modified"].timestamp() if v["last_modified"] else 0.0,
            ),
            reverse=True,
        )
        return versions

    def generate_presigned_download_url(
        self,
        s3_key: str,
        display_name: str,
        version_id: str | None = None,
        inline: bool = False,
        expires_in: int | None = None,
    ) -> str:
        """Generate a short-lived SigV4 presigned URL via the public S3 client."""
        safe_name = sanitize_display_name(display_name)
        disposition = "inline" if inline else "attachment"
        params: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": s3_key,
            "ResponseContentDisposition": f'{disposition}; filename="{safe_name}"',
            "ResponseContentType": "application/pdf",
        }
        if version_id and version_id.strip() and version_id.strip() != "null":
            params["VersionId"] = version_id.strip()

        ttl = expires_in or self._cfg.presigned_url_expires_seconds
        try:
            return str(
                self.public_client.generate_presigned_url(
                    ClientMethod="get_object",
                    Params=params,
                    ExpiresIn=ttl,
                )
            )
        except (ClientError, BotoCoreError) as exc:
            logger.exception("Presigned URL generation failed for key=%s", s3_key)
            raise StorageError(f"Failed to generate download link: {exc}") from exc

    def head_bucket(self) -> bool:
        """Verify that the configured S3 bucket exists and is accessible."""
        try:
            self.internal_client.head_bucket(Bucket=self.bucket)
            return True
        except (ClientError, BotoCoreError):
            return False


s3_client = S3StorageClient()
