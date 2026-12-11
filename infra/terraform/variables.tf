variable "aws_region" {
  description = "AWS region (AWS Academy Learner Lab uses us-east-1)."
  type        = string
  default     = "us-east-1"
}

variable "use_local_floci" {
  description = "When true, routes AWS provider calls to the local Floci emulator instead of real AWS."
  type        = bool
  default     = false
}

variable "floci_endpoint" {
  description = "Local Floci endpoint URL used when use_local_floci = true."
  type        = string
  default     = "http://localhost:4566"
}

variable "project_name" {
  description = "Prefix used for tagging and naming ExamVault AWS resources."
  type        = string
  default     = "examvault"
}

variable "vpc_cidr" {
  description = "CIDR block for the custom ExamVault VPC."
  type        = string
  default     = "10.10.0.0/16"
}

variable "public_subnet_cidr" {
  description = "CIDR block for the Public Subnet hosting the EC2 instance."
  type        = string
  default     = "10.10.1.0/24"
}

variable "private_subnet_cidr" {
  description = "CIDR block for the intentionally isolated Private Subnet (no IGW, no NAT Gateway)."
  type        = string
  default     = "10.10.2.0/24"
}

variable "availability_zone" {
  description = "Availability Zone for subnets, EC2 instance, and attached EBS volume."
  type        = string
  default     = "us-east-1a"
}

variable "my_ip_cidr" {
  description = "Your workstation public IPv4 CIDR allowed for SSH (port 22), e.g., 203.0.113.10/32."
  type        = string
}

variable "ec2_instance_connect_cidrs" {
  description = "AWS EC2 Instance Connect service ranges allowed to reach SSH (22), so the browser-based Connect button works. Default is the published us-east-1 range; set to [] to disable."
  type        = list(string)
  default     = ["18.206.107.24/29"]
}

variable "instance_type" {
  description = "EC2 instance type (Learner Lab cost-conscious default: t3.micro)."
  type        = string
  default     = "t3.micro"
}

variable "ami_id" {
  description = "Optional AMI ID override. Leave null on real AWS to auto-select the latest Ubuntu 22.04 LTS AMI."
  type        = string
  default     = null
}

variable "key_name" {
  description = "Pre-existing EC2 SSH key pair name in AWS Academy Learner Lab."
  type        = string
  default     = "vockey"
}

variable "iam_instance_profile" {
  description = "Pre-existing Learner Lab IAM instance profile name (Learner Lab blocks iam:CreateRole)."
  type        = string
  default     = "LabInstanceProfile"
}

variable "ebs_volume_size_gb" {
  description = "Dedicated gp3 EBS volume size (GB) mounted at /mnt/ebs for PostgreSQL data."
  type        = number
  default     = 5
}

variable "s3_bucket_prefix" {
  description = "Globally unique lowercase prefix for the private S3 exam archive bucket."
  type        = string
  default     = "examvault-cse363-archive"
}
