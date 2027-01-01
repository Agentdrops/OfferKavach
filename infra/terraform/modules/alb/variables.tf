variable "name" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  description = "Public subnets for the load balancer."
  type        = list(string)
}

variable "security_group_id" {
  type = string
}

variable "certificate_arn" {
  description = "ACM certificate in the same region as the load balancer."
  type        = string
}

variable "ssl_policy" {
  type    = string
  default = "ELBSecurityPolicy-TLS13-1-2-2021-06"
}

variable "frontend_port" {
  type    = number
  default = 3000
}

variable "frontend_health_check_path" {
  description = "Any path the frontend answers with a 2xx or 3xx without a session and without calling the API."
  type        = string
  default     = "/login"
}

variable "api_port" {
  type    = number
  default = 8000
}

variable "api_health_check_path" {
  type    = string
  default = "/healthz"
}

variable "api_public_path_patterns" {
  description = "Path patterns sent to the API from the internet. Everything else goes to the frontend."
  type        = list(string)
  default     = ["/api/v1/webhooks/*"]
}

variable "idle_timeout" {
  description = "Seconds the load balancer keeps an idle connection open."
  type        = number
  default     = 60
}

variable "deletion_protection" {
  type    = bool
  default = true
}
