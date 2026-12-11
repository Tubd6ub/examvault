# =============================================================================
# ExamVault Core MVP Infrastructure (AWS Academy Learner Lab — us-east-1)
#
# Learner Lab Guardrails:
# - ZERO aws_iam_* resources (Learner Lab forbids iam:CreateRole / iam:CreateUser).
# - Attaches pre-existing LabInstanceProfile (LabRole) to EC2.
# - NO NAT Gateway (Private Subnet is intentionally isolated without hourly NAT cost).
# - NO Elastic IP (EC2 receives a dynamic Public IPv4 after 4-hour Learner Lab stops).
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Custom VPC & Public / Private Network Segmentation
# -----------------------------------------------------------------------------
resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = {
    Name = "${var.project_name}-vpc"
  }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id

  tags = {
    Name = "${var.project_name}-igw"
  }
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.public_subnet_cidr
  availability_zone       = var.availability_zone
  map_public_ip_on_launch = true

  tags = {
    Name = "${var.project_name}-public-subnet"
    Tier = "public"
  }
}

# Intentionally reserved/empty in Core MVP to demonstrate VPC segmentation
# without incurring hourly NAT Gateway charges.
resource "aws_subnet" "private" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.private_subnet_cidr
  availability_zone       = var.availability_zone
  map_public_ip_on_launch = false

  tags = {
    Name = "${var.project_name}-private-subnet"
    Tier = "private"
  }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = {
    Name = "${var.project_name}-public-rt"
  }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# Separate Private Route Table: VPC-local route only (NO IGW, NO NAT Gateway).
resource "aws_route_table" "private" {
  vpc_id = aws_vpc.main.id

  tags = {
    Name = "${var.project_name}-private-rt"
  }
}

resource "aws_route_table_association" "private" {
  subnet_id      = aws_subnet.private.id
  route_table_id = aws_route_table.private.id
}

# -----------------------------------------------------------------------------
# 2. Security Group (Allow HTTP 80 + Restricted SSH 22; Block PostgreSQL 5432)
# -----------------------------------------------------------------------------
resource "aws_security_group" "ec2" {
  name        = "${var.project_name}-ec2-sg"
  description = "Allow HTTP 80 globally and SSH 22 from operator CIDR; PostgreSQL 5432 is strictly unexposed"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "Public HTTP traffic to ExamVault web application"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "Restricted SSH administration from operator IP CIDR"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.my_ip_cidr]
  }

  # Lets the console's "EC2 Instance Connect" browser terminal (used in the
  # course labs) reach SSH. This is AWS's own service range, not the internet.
  dynamic "ingress" {
    for_each = length(var.ec2_instance_connect_cidrs) > 0 ? [1] : []
    content {
      description = "SSH from the AWS EC2 Instance Connect service (browser terminal)"
      from_port   = 22
      to_port     = 22
      protocol    = "tcp"
      cidr_blocks = var.ec2_instance_connect_cidrs
    }
  }

  # Intentionally NO ingress rule for TCP 5432 (PostgreSQL stays internal-only).

  egress {
    description = "Allow outbound HTTPS/DNS/package downloads and S3 API calls"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.project_name}-ec2-sg"
  }
}

# -----------------------------------------------------------------------------
# 3. Compute (Single t3.micro EC2 Instance with LabInstanceProfile)
# -----------------------------------------------------------------------------
data "aws_ami" "ubuntu" {
  count       = var.ami_id == null ? 1 : 0
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd/ubuntu-jammy-22.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

resource "aws_instance" "app" {
  ami                         = var.ami_id != null ? var.ami_id : data.aws_ami.ubuntu[0].id
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.public.id
  vpc_security_group_ids      = [aws_security_group.ec2.id]
  associate_public_ip_address = true
  key_name                    = var.key_name
  iam_instance_profile        = var.iam_instance_profile

  root_block_device {
    volume_size           = 8
    volume_type           = "gp3"
    encrypted             = true
    delete_on_termination = true
  }

  # Hop limit = 2 ensures Docker containers on the internal bridge network can
  # retrieve LabRole temporary credentials via IMDSv2 (169.254.169.254).
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  tags = {
    Name = "${var.project_name}-ec2"
  }
}

# -----------------------------------------------------------------------------
# 4. Persistent Block Storage (Dedicated 5 GB gp3 EBS for PostgreSQL)
# -----------------------------------------------------------------------------
resource "aws_ebs_volume" "pgdata" {
  availability_zone = aws_instance.app.availability_zone
  size              = var.ebs_volume_size_gb
  type              = "gp3"
  encrypted         = true

  tags = {
    Name    = "${var.project_name}-pgdata-ebs"
    Purpose = "PostgreSQL persistent data (/mnt/ebs/pgdata)"
  }
}

resource "aws_volume_attachment" "pgdata" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.pgdata.id
  instance_id = aws_instance.app.id
}

# -----------------------------------------------------------------------------
# 5. Private Versioned Object Storage (Amazon S3)
# -----------------------------------------------------------------------------
resource "random_id" "bucket_suffix" {
  byte_length = 4
}

resource "aws_s3_bucket" "exams" {
  bucket = "${var.s3_bucket_prefix}-${random_id.bucket_suffix.hex}"

  tags = {
    Name    = "${var.project_name}-s3-bucket"
    Purpose = "Private versioned exam and verified solution PDFs"
  }
}

resource "aws_s3_bucket_public_access_block" "exams" {
  bucket = aws_s3_bucket.exams.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "exams" {
  bucket = aws_s3_bucket.exams.id

  versioning_configuration {
    status = "Enabled"
  }
}
