# Purpose: Verify cross-account silver read grants without contacting AWS.
mock_provider "aws" {}

variables {
  reader = "arn:aws:iam::111122223333:role/silver-reader"
  silver_buckets = {
    artifacts = "crux-analysis-881004720495-us-east-1"
    silver_v2 = "crux-analysis-silver-v2-881004720495-us-east-1"
  }
}

run "no_readers_keeps_transport_only_policies" {
  command = apply
  variables {
    silver_reader_role_arns = []
  }

  assert {
    condition     = alltrue([for policy in values(aws_s3_bucket_policy.storage) : length(jsondecode(policy.policy).Statement) == 1])
    error_message = "Every bucket must only deny insecure transport when no readers are configured."
  }
}

run "readers_list_runs_and_read_silver_objects_in_silver_buckets" {
  command = apply
  variables {
    silver_reader_role_arns = [var.reader]
  }

  assert {
    condition = alltrue([for bucket, name in var.silver_buckets : nonsensitive(jsondecode(aws_s3_bucket_policy.storage[bucket].policy).Statement[1] == {
      Sid       = "SilverReadersList"
      Effect    = "Allow"
      Principal = { AWS = [var.reader] }
      Action    = "s3:ListBucket"
      Resource  = "arn:aws:s3:::${name}"
      Condition = { StringLike = { "s3:prefix" = ["runs/", "runs/*"] } }
    })])
    error_message = "Readers must list only run prefixes in each silver bucket."
  }
  assert {
    condition = alltrue([for bucket, name in var.silver_buckets : nonsensitive(jsondecode(aws_s3_bucket_policy.storage[bucket].policy).Statement[2] == {
      Sid       = "SilverReadersGet"
      Effect    = "Allow"
      Principal = { AWS = [var.reader] }
      Action    = "s3:GetObject"
      Resource  = "arn:aws:s3:::${name}/runs/*/silver/*"
    })])
    error_message = "Readers must read only silver objects in each silver bucket."
  }
  assert {
    condition     = alltrue([for bucket in keys(var.silver_buckets) : nonsensitive(length(jsondecode(aws_s3_bucket_policy.storage[bucket].policy).Statement)) == 3])
    error_message = "Silver buckets must add exactly the list and read statements."
  }
  assert {
    condition     = length(jsondecode(aws_s3_bucket_policy.storage["state"].policy).Statement) == 1
    error_message = "State bucket must never grant readers access."
  }
  assert {
    condition     = keys(aws_s3_bucket_policy.storage) == ["artifacts", "silver_v2", "state"]
    error_message = "Reader checks must cover every bucket."
  }
  assert {
    condition     = issensitive(aws_s3_bucket_policy.storage["artifacts"].policy) && issensitive(aws_s3_bucket_policy.storage["silver_v2"].policy)
    error_message = "Policies naming reader roles must be hidden from plan output."
  }
}

run "rejects_non_role_principals" {
  command = plan
  variables {
    silver_reader_role_arns = ["arn:aws:iam::111122223333:root"]
  }
  expect_failures = [var.silver_reader_role_arns]
}
