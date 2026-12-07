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
variable "image_digest" {
  type     = string
  default  = null
  nullable = true
  validation {
    condition     = var.image_digest == null || can(regex("^sha256:[a-f0-9]{64}$", var.image_digest))
    error_message = "Use an immutable sha256 image digest, or null for initial bootstrap."
  }
}
