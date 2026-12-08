# Purpose: Verify cross-account silver read grants without contacting AWS.
mock_provider "aws" {}

run "no_readers_keeps_transport_only_policies" {
  command = apply

  assert {
    condition     = length(jsondecode(aws_s3_bucket_policy.storage["artifacts"].policy).Statement) == 1
    error_message = "Artifacts bucket must only deny insecure transport when no readers are configured."
  }
  assert {
    condition     = alltrue([for name, policy in aws_s3_bucket_policy.storage : length(jsondecode(policy.policy).Statement) == 1 if name != "artifacts"])
    error_message = "Other buckets must only deny insecure transport."
  }
}

run "readers_get_listing_and_silver_objects_only" {
  command = apply
  variables {
    silver_reader_role_arns = ["arn:aws:iam::111122223333:role/silver-reader"]
  }

  assert {
    condition = jsondecode(aws_s3_bucket_policy.storage["artifacts"].policy).Statement[1] == {
      Sid       = "SilverReadersList"
      Effect    = "Allow"
      Principal = { AWS = ["arn:aws:iam::111122223333:role/silver-reader"] }
      Action    = "s3:ListBucket"
      Resource  = "arn:aws:s3:::crux-analysis-881004720495-us-east-1"
      Condition = { StringLike = { "s3:prefix" = ["runs/", "runs/*"] } }
    }
    error_message = "Readers must list only run prefixes."
  }
  assert {
    condition = jsondecode(aws_s3_bucket_policy.storage["artifacts"].policy).Statement[2] == {
      Sid       = "SilverReadersGet"
      Effect    = "Allow"
      Principal = { AWS = ["arn:aws:iam::111122223333:role/silver-reader"] }
      Action    = "s3:GetObject"
      Resource  = "arn:aws:s3:::crux-analysis-881004720495-us-east-1/runs/*/silver/*"
    }
    error_message = "Readers must read only silver objects."
  }
  assert {
    condition     = length(jsondecode(aws_s3_bucket_policy.storage["artifacts"].policy).Statement) == 3
    error_message = "Artifacts bucket must add exactly the list and read statements."
  }
  assert {
    condition     = alltrue([for name, policy in aws_s3_bucket_policy.storage : length(jsondecode(policy.policy).Statement) == 1 if name != "artifacts"])
    error_message = "Other buckets must never grant readers access."
  }
  assert {
    condition     = keys(aws_s3_bucket_policy.storage) == ["artifacts", "silver_v2", "state"]
    error_message = "Reader checks must cover every bucket."
  }
}

run "rejects_non_role_principals" {
  command = plan
  variables {
    silver_reader_role_arns = ["arn:aws:iam::111122223333:root"]
  }
  expect_failures = [var.silver_reader_role_arns]
}
