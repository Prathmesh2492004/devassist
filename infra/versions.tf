terraform {
  # 1.10+ for S3 state locking without DynamoDB (use_lockfile).
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # State lives in an S3 bucket you create once by hand. Settings go in backend.hcl
  # (see backend.hcl.example): terraform init -backend-config=backend.hcl
  backend "s3" {}
}
