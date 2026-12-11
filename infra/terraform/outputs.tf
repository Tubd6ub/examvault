output "ec2_public_ip" {
  description = "Current dynamic Public IPv4 of the ExamVault EC2 instance (changes after 4-hour Learner Lab stop/start)."
  value       = aws_instance.app.public_ip
}

output "ec2_instance_id" {
  description = "EC2 instance ID hosting the ExamVault Docker Compose stack."
  value       = aws_instance.app.id
}

output "vpc_id" {
  description = "ID of the custom 10.10.0.0/16 ExamVault VPC."
  value       = aws_vpc.main.id
}

output "public_subnet_id" {
  description = "ID of the 10.10.1.0/24 Public Subnet."
  value       = aws_subnet.public.id
}

output "private_subnet_id" {
  description = "ID of the 10.10.2.0/24 isolated Private Subnet (no IGW, no NAT Gateway)."
  value       = aws_subnet.private.id
}

output "ebs_volume_id" {
  description = "ID of the dedicated 5 GB gp3 EBS volume mounted at /mnt/ebs."
  value       = aws_ebs_volume.pgdata.id
}

output "s3_bucket_name" {
  description = "Globally unique private, versioned S3 bucket name for ExamVault PDFs."
  value       = aws_s3_bucket.exams.bucket
}

output "app_url" {
  description = "HTTP URL for the deployed ExamVault web application."
  value       = "http://${aws_instance.app.public_ip}"
}
