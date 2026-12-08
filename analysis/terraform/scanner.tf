# Purpose: Run scanner stages separately, without the pipeline's task privileges.
resource "aws_iam_role" "scanner" {
  name               = "${local.name}-scanner"
  assume_role_policy = local.task_trust
}

resource "aws_iam_role_policy" "scanner" {
  role = aws_iam_role.scanner.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    {
      Effect = "Allow", Action = ["s3:ListBucket"], Resource = aws_s3_bucket.storage["artifacts"].arn,
      Condition = { StringLike = { "s3:prefix" = [
        "runs/*/*/scanner/v1/writer.json",
        "runs/*/*/scanner/v1/checkpoint.json"
      ] } }
    },
    {
      Effect = "Allow", Action = ["s3:GetObject"], Resource = [
        "${aws_s3_bucket.storage["artifacts"].arn}/runs/*/*/silver/manifest.json",
        "${aws_s3_bucket.storage["artifacts"].arn}/runs/*/*/silver/v*/analysis.duckdb",
        "${aws_s3_bucket.storage["artifacts"].arn}/runs/*/*/scanner/input/paper.toml"
      ]
    },
    {
      Effect   = "Allow", Action = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"],
      Resource = "${aws_s3_bucket.storage["artifacts"].arn}/runs/*/*/scanner/v1/*"
    },
    {
      Effect   = "Allow", Action = ["ssm:GetParameter"],
      Resource = "arn:aws:ssm:${var.region}:${var.account_id}:parameter/crux/analysis/openrouter"
    }
  ] })
}

resource "aws_ecs_task_definition" "scanner" {
  count                    = var.image_digest == null ? 0 : 1
  family                   = "${local.name}-scanner"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "4096"
  memory                   = "16384"
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.scanner.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  ephemeral_storage { size_in_gib = 200 }
  container_definitions = jsonencode([{
    name      = "scanner"
    image     = "${aws_ecr_repository.pipeline.repository_url}@${var.image_digest}"
    essential = true
    command   = ["scanner", "--help"]
    environment = [
      { name = "ARTIFACT_BUCKET", value = aws_s3_bucket.storage["artifacts"].id },
      { name = "AWS_DEFAULT_REGION", value = var.region }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.pipeline.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "scanner"
      }
    }
  }])
}