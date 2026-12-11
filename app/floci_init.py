"""One-shot local Floci S3 initializer (used only by compose.dev.yaml).

Waits for Floci to accept requests, creates the local S3 bucket if absent,
enables all 4 Block Public Access settings, and enables S3 Bucket Versioning.
"""

from __future__ import annotations

import logging
import os
import sys
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("floci-init")


def main() -> int:
    endpoint_url = os.getenv("AWS_ENDPOINT_URL", "http://floci:4566").strip()
    region = os.getenv("AWS_REGION", "us-east-1").strip()
    bucket = os.getenv("S3_BUCKET_NAME", "examvault-local-bucket").strip()

    client = boto3.client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "test"),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
        config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
    )

    for attempt in range(1, 31):
        try:
            client.list_buckets()
            logger.info("Floci S3 endpoint is ready at %s", endpoint_url)
            break
        except Exception as exc:
            logger.info("Waiting for Floci (%d/30): %s", attempt, exc)
            time.sleep(1.0)
    else:
        logger.error("Timed out waiting for Floci at %s", endpoint_url)
        return 1

    try:
        client.head_bucket(Bucket=bucket)
        logger.info("Bucket '%s' already exists.", bucket)
    except ClientError:
        create_kwargs = {"Bucket": bucket}
        if region != "us-east-1":
            create_kwargs["CreateBucketConfiguration"] = {
                "LocationConstraint": region
            }
        client.create_bucket(**create_kwargs)
        logger.info("Created local S3 bucket '%s'.", bucket)

    try:
        client.put_public_access_block(
            Bucket=bucket,
            PublicAccessBlockConfiguration={
                "BlockPublicAcls": True,
                "IgnorePublicAcls": True,
                "BlockPublicPolicy": True,
                "RestrictPublicBuckets": True,
            },
        )
        logger.info("Enabled S3 Block Public Access on '%s'.", bucket)
    except (ClientError, BotoCoreError) as exc:
        logger.warning("Block Public Access call returned warning: %s", exc)

    client.put_bucket_versioning(
        Bucket=bucket,
        VersioningConfiguration={"Status": "Enabled"},
    )
    versioning = client.get_bucket_versioning(Bucket=bucket)
    logger.info(
        "Bucket '%s' versioning status: %s",
        bucket,
        versioning.get("Status"),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
