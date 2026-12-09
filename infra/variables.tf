variable "region" {
  description = "AWS region. Mumbai is closest to the expected users."
  type        = string
  default     = "ap-south-1"
}

variable "availability_zones" {
  description = "Two zones: the load balancer and the database subnet group need two."
  type        = list(string)
  default     = ["ap-south-1a", "ap-south-1b"]

  validation {
    condition     = length(var.availability_zones) == 2
    error_message = "Give exactly two availability zones."
  }
}

variable "environment" {
  description = "Name of this copy of the stack, used in resource names."
  type        = string
  default     = "prod"
}

variable "domain_name" {
  description = "The web app is served here and the API at api.<domain_name>."
  type        = string
}

variable "hosted_zone_id" {
  description = "Route 53 hosted zone that holds domain_name."
  type        = string
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "instance_type" {
  description = "Runs the API, worker, web app, Redis and Ollama. The two local models need about 4 GB of memory, so 8 GB is the floor."
  type        = string
  default     = "t3.large"
}

variable "root_volume_gb" {
  description = "Docker images, the Ollama models (2.5 GB) and cloned repositories."
  type        = number
  default     = 40
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_storage_gb" {
  type    = number
  default = 20
}

variable "db_max_storage_gb" {
  description = "Storage grows on its own up to this size."
  type        = number
  default     = 100
}

variable "alert_email" {
  description = "Receives CloudWatch alarms. AWS emails a confirmation link first."
  type        = string
}

variable "github_repository" {
  description = "owner/name of the repository whose Actions may deploy."
  type        = string
  default     = "Prathmesh2492004/devassist"
}


variable "log_retention_days" {
  type    = number
  default = 14
}
