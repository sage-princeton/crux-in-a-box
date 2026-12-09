# Purpose: Provision private storage, a registry, and on-demand Fargate analysis jobs.
locals {
  name = "crux-analysis"
  buckets = {
    artifacts = "${local.name}-${var.account_id}-${var.region}"
    silver_v2 = "${local.name}-silver-v2-${var.account_id}-${var.region}"
    state     = "${local.name}-state-${var.account_id}-${var.region}"
  }
  silver_reader_scopes = {
    artifacts = { list = { Condition = { StringLike = { "s3:prefix" = ["runs/", "runs/*"] } } }, objects = "runs/*/silver/*" }
    silver_v2 = { list = {}, objects = "*" }
  }
  bucket_reader_statements = merge({ for bucket in keys(local.buckets) : bucket => [] }, {
    for bucket, scope in local.silver_reader_scopes : bucket => [
      for statement in [
        merge({
          Sid       = "SilverReadersList"
          Effect    = "Allow"
          Principal = { AWS = var.silver_reader_role_arns }
          Action    = "s3:ListBucket"
          Resource  = "arn:aws:s3:::${local.buckets[bucket]}"
        }, scope.list),
        {
          Sid       = "SilverReadersGet"
          Effect    = "Allow"
          Principal = { AWS = var.silver_reader_role_arns }
          Action    = "s3:GetObject"
          Resource  = "arn:aws:s3:::${local.buckets[bucket]}/${scope.objects}"
        },
      ] : statement if nonsensitive(length(var.silver_reader_role_arns)) > 0
    ]
  })
  task_trust = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ecs-tasks.amazonaws.com" }
  }] })
  pipeline_environment = [
    { name = "ARTIFACT_BUCKET", value = aws_s3_bucket.storage["artifacts"].id },
    { name = "AWS_DEFAULT_REGION", value = var.region }
  ]
  pipeline_container = {
    name      = "pipeline"
    image     = "${aws_ecr_repository.pipeline.repository_url}@${var.image_digest == null ? "" : var.image_digest}"
    essential = true
    command   = ["--help"]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.pipeline.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "pipeline"
      }
    }
  }
}

resource "aws_s3_bucket" "storage" {
  for_each = local.buckets
  bucket   = each.value
  lifecycle { prevent_destroy = true }
}
resource "aws_s3_bucket_public_access_block" "storage" {
  for_each                = aws_s3_bucket.storage
  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_versioning" "storage" {
  for_each = aws_s3_bucket.storage
  bucket   = each.value.id
  versioning_configuration { status = "Enabled" }
}
resource "aws_s3_bucket_server_side_encryption_configuration" "storage" {
  for_each = aws_s3_bucket.storage
  bucket   = each.value.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}
resource "aws_s3_bucket_policy" "storage" {
  for_each = aws_s3_bucket.storage
  bucket   = each.value.id
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([{
    Effect    = "Deny", Principal = "*", Action = "s3:*",
    Resource  = [each.value.arn, "${each.value.arn}/*"],
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }], local.bucket_reader_statements[each.key]) })
}
resource "aws_ecr_repository" "pipeline" {
  name                 = local.name
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
}
resource "aws_ecs_cluster" "pipeline" { name = local.name }
resource "aws_cloudwatch_log_group" "pipeline" {
  name              = "/ecs/${local.name}"
  retention_in_days = 30
}
resource "aws_security_group" "pipeline" {
  name        = local.name
  description = "On-demand analysis tasks; no inbound access"
  vpc_id      = var.vpc_id
}
resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.pipeline.id
  description       = "HTTPS to AWS, Langfuse and model APIs"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}
resource "aws_iam_role" "execution" {
  name               = "${local.name}-execution"
  assume_role_policy = local.task_trust
}
resource "aws_iam_role_policy" "execution" {
  role = aws_iam_role.execution.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" },
    { Effect = "Allow", Action = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"], Resource = aws_ecr_repository.pipeline.arn },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "${aws_cloudwatch_log_group.pipeline.arn}:*" }
  ] })
}
resource "aws_iam_role" "task" {
  name               = "${local.name}-task"
  assume_role_policy = local.task_trust
}
resource "aws_iam_role_policy" "task" {
  role = aws_iam_role.task.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["s3:ListBucket", "s3:GetBucketLocation"], Resource = aws_s3_bucket.storage["artifacts"].arn },
    { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"], Resource = "${aws_s3_bucket.storage["artifacts"].arn}/runs/*" },
    { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = "arn:aws:ssm:${var.region}:${var.account_id}:parameter/crux/system/env" }
  ] })
}
resource "aws_iam_role" "enrichment" {
  name               = "${local.name}-silver-v2-task"
  assume_role_policy = local.task_trust
}
resource "aws_iam_role_policy" "enrichment" {
  role = aws_iam_role.enrichment.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["s3:GetObject"], Resource = [
      "${aws_s3_bucket.storage["artifacts"].arn}/runs/*/silver/manifest.json",
      "${aws_s3_bucket.storage["artifacts"].arn}/runs/*/silver/v3/analysis.duckdb"
    ] },
    { Effect = "Allow", Action = ["s3:PutObject", "s3:AbortMultipartUpload"], Resource = "${aws_s3_bucket.storage["silver_v2"].arn}/*.duckdb" },
    # IAM's * also matches slashes; exclude nested keys from this role's write access.
    { Effect = "Deny", Action = ["s3:PutObject", "s3:AbortMultipartUpload"], Resource = "${aws_s3_bucket.storage["silver_v2"].arn}/*/*" }
  ] })
}
resource "aws_ecs_task_definition" "pipeline" {
  count                    = var.image_digest == null ? 0 : 1
  family                   = local.name
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "4096"
  memory                   = "16384"
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  ephemeral_storage { size_in_gib = 200 }
  container_definitions = jsonencode([merge(local.pipeline_container, { environment = local.pipeline_environment })])
}
resource "aws_ecs_task_definition" "enrichment" {
  count                    = var.image_digest == null ? 0 : 1
  family                   = "${local.name}-silver-v2"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "4096"
  memory                   = "16384"
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.enrichment.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  ephemeral_storage { size_in_gib = 200 }
  container_definitions = jsonencode([merge(local.pipeline_container, {
    environment = concat(local.pipeline_environment, [
      { name = "SILVER_V2_BUCKET", value = aws_s3_bucket.storage["silver_v2"].id }
    ])
  })])
}
