# Purpose: Define deployment identity and the image digest used after ECR bootstrap.
variable "account_id" {
  type    = string
  default = "881004720495"
}
variable "region" {
  type    = string
  default = "us-east-1"
}
variable "vpc_id" {
  type    = string
  default = "vpc-00d200bee97cd5c8e"
}
variable "subnet_id" {
  type    = string
  default = "subnet-0cfb9169132222d06"
}
variable "silver_reader_role_arns" {
  description = "IAM roles, usually in other AWS accounts, that may read silver datasets. Set only in the gitignored silver_readers.auto.tfvars.json; plans stop when it is missing."
  type        = list(string)
  nullable    = false
  sensitive   = true
  validation {
    condition     = alltrue([for arn in var.silver_reader_role_arns : can(regex("^arn:aws:iam::[0-9]{12}:role/.+$", arn))])
    error_message = "Use IAM role ARNs such as arn:aws:iam::111122223333:role/silver-reader."
  }
}
variable "image_digest" {
  type     = string
  default  = null
  nullable = true
  validation {
    condition     = var.image_digest == null || can(regex("^sha256:[a-f0-9]{64}$", var.image_digest))
    error_message = "Use an immutable sha256 image digest, or null for initial bootstrap."
  }
}
