terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

# Supports both real AWS Academy Learner Lab (use_local_floci = false)
# and local Floci emulation (use_local_floci = true).
# On real AWS, credentials are supplied via temporary Learner Lab session
# environment variables (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY,
# AWS_SESSION_TOKEN) or ~/.aws/credentials — never hardcoded in Terraform.
provider "aws" {
  region                      = var.aws_region
  access_key                  = var.use_local_floci ? "test" : null
  secret_key                  = var.use_local_floci ? "test" : null
  s3_use_path_style           = var.use_local_floci
  skip_credentials_validation = var.use_local_floci
  skip_metadata_api_check     = var.use_local_floci
  skip_requesting_account_id  = var.use_local_floci

  endpoints {
    ec2 = var.use_local_floci ? var.floci_endpoint : null
    s3  = var.use_local_floci ? var.floci_endpoint : null
    sts = var.use_local_floci ? var.floci_endpoint : null
  }

  default_tags {
    tags = {
      Project     = "ExamVault"
      Course      = "CSE363"
      Environment = var.use_local_floci ? "local-floci" : "aws-learner-lab"
      ManagedBy   = "Terraform"
    }
  }
}
