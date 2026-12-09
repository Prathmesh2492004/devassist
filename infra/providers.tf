provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "devassist"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

locals {
  name       = "devassist-${var.environment}"
  api_domain = "api.${var.domain_name}"
  web_domain = var.domain_name
}
