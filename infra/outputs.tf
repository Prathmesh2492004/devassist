output "web_url" {
  value = "https://${local.web_domain}"
}

output "api_url" {
  value = "https://${local.api_domain}"
}

output "instance_id" {
  description = "Open a shell with: aws ssm start-session --target <instance_id>"
  value       = aws_instance.app.id
}

output "ecr_registry" {
  value = split("/", aws_ecr_repository.app["api"].repository_url)[0]
}

output "deploy_role_arn" {
  description = "Set as the AWS_DEPLOY_ROLE_ARN variable in the GitHub repository."
  value       = aws_iam_role.deploy.arn
}

output "app_settings_prefix" {
  description = "Put app settings (GITHUB_CLIENT_SECRET, ...) under this SSM path."
  value       = "/${local.name}/app/"
}

output "database_endpoint" {
  value = aws_db_instance.main.address
}
