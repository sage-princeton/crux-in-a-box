# Purpose: Expose stable operator inputs without credentials or payload data.
output "state_bucket" { value = aws_s3_bucket.storage["state"].id }
output "configuration" {
  value = {
    region                     = var.region
    bucket                     = aws_s3_bucket.storage["artifacts"].id
    repository_url             = aws_ecr_repository.pipeline.repository_url
    cluster                    = aws_ecs_cluster.pipeline.arn
    task_definition            = try(aws_ecs_task_definition.pipeline[0].arn, null)
    enrichment_task_definition = try(aws_ecs_task_definition.enrichment[0].arn, null)
    silver_v2_bucket           = aws_s3_bucket.storage["silver_v2"].id
    subnet                     = var.subnet_id
    security_group             = aws_security_group.pipeline.id
    log_group                  = aws_cloudwatch_log_group.pipeline.name
  }
}
