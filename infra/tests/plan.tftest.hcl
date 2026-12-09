# terraform test: plans the whole stack against a mocked AWS provider, so it needs no AWS
# account or credentials, and checks the settings that matter most.

mock_provider "aws" {
  mock_resource "aws_db_instance" {
    defaults = {
      master_user_secret = [{ secret_arn = "arn:aws:secretsmanager:ap-south-1:123456789012:secret:rds-db", kms_key_id = "", secret_status = "active" }]
      address            = "devassist-prod.abc.ap-south-1.rds.amazonaws.com"
    }
  }
  mock_resource "aws_ecr_repository" {
    defaults = {
      arn            = "arn:aws:ecr:ap-south-1:123456789012:repository/devassist/api"
      repository_url = "123456789012.dkr.ecr.ap-south-1.amazonaws.com/devassist/api"
    }
  }
  mock_resource "aws_iam_openid_connect_provider" {
    defaults = { arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:ap-south-1:123456789012:log-group:/devassist-prod/app" }
  }
  mock_resource "aws_iam_instance_profile" {
    defaults = { arn = "arn:aws:iam::123456789012:instance-profile/devassist-prod-app" }
  }
  mock_resource "aws_instance" {
    defaults = { arn = "arn:aws:ec2:ap-south-1:123456789012:instance/i-0123456789abcdef0" }
  }
  mock_resource "aws_lb" {
    defaults = {
      arn        = "arn:aws:elasticloadbalancing:ap-south-1:123456789012:loadbalancer/app/devassist-prod/50dc6c495c0c9188"
      arn_suffix = "app/devassist-prod/50dc6c495c0c9188"
    }
  }
  mock_resource "aws_lb_target_group" {
    defaults = {
      arn        = "arn:aws:elasticloadbalancing:ap-south-1:123456789012:targetgroup/devassist-prod/73e2d6bc24d8a067"
      arn_suffix = "targetgroup/devassist-prod/73e2d6bc24d8a067"
    }
  }
  mock_resource "aws_lb_listener" {
    defaults = { arn = "arn:aws:elasticloadbalancing:ap-south-1:123456789012:listener/app/devassist-prod/50dc6c495c0c9188/f2f7dc8efc522ab2" }
  }
  mock_resource "aws_acm_certificate" {
    defaults = {
      arn = "arn:aws:acm:ap-south-1:123456789012:certificate/12345678-1234-1234-1234-123456789012"
      domain_validation_options = [
        { domain_name = "devassist.example.com", resource_record_name = "_a.devassist.example.com.", resource_record_type = "CNAME", resource_record_value = "_a.acm-validations.aws." },
        { domain_name = "api.devassist.example.com", resource_record_name = "_b.api.devassist.example.com.", resource_record_type = "CNAME", resource_record_value = "_b.acm-validations.aws." },
      ]
    }
  }
  mock_resource "aws_acm_certificate_validation" {
    defaults = { certificate_arn = "arn:aws:acm:ap-south-1:123456789012:certificate/12345678-1234-1234-1234-123456789012" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/devassist-prod" }
  }
  mock_resource "aws_launch_template" {
    defaults = { id = "lt-0123456789abcdef0", latest_version = 1 }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:ap-south-1:123456789012:devassist-prod-alerts" }
  }
}

variables {
  domain_name    = "devassist.example.com"
  hosted_zone_id = "Z0123456789ABCDEFGHIJ"
  alert_email    = "alerts@example.com"
}

run "plan" {
  command = apply # against the mock provider: nothing is created on AWS

  assert {
    condition     = aws_db_instance.main.publicly_accessible == false && aws_db_instance.main.storage_encrypted
    error_message = "The database must be private and encrypted."
  }

  assert {
    condition     = aws_db_instance.main.manage_master_user_password
    error_message = "The database password must stay in Secrets Manager, out of Terraform state."
  }

  assert {
    condition     = aws_db_instance.main.deletion_protection && aws_db_instance.main.backup_retention_period >= 7
    error_message = "The database needs deletion protection and a week of backups."
  }

  assert {
    condition     = length([for r in [aws_vpc_security_group_ingress_rule.app_web, aws_vpc_security_group_ingress_rule.app_api] : r if r.cidr_ipv4 != null]) == 0
    error_message = "Only the load balancer may reach the app server."
  }

  assert {
    condition     = aws_launch_template.app.metadata_options[0].http_tokens == "required"
    error_message = "The app server must require IMDSv2."
  }

  assert {
    condition     = aws_lb_listener.http.default_action[0].type == "redirect"
    error_message = "Plain HTTP must redirect to HTTPS."
  }

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.main) == 8
    error_message = "Expected 8 alarms."
  }

  assert {
    condition     = output.api_url == "https://api.devassist.example.com"
    error_message = "The API lives on the api. subdomain."
  }

  assert {
    condition     = strcontains(jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"], "ref:refs/heads/main")
    error_message = "Only the main branch may deploy."
  }
}
