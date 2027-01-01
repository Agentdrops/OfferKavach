variable "name" {
  description = "Name of the configuration set."
  type        = string
}

variable "domain" {
  description = "Domain that email is sent from, for example example.com or mail.example.com."
  type        = string
}

variable "mail_from_subdomain" {
  description = "Optional custom MAIL FROM subdomain label, for example \"bounce\" for bounce.<domain>. Empty uses the amazonses.com default."
  type        = string
  default     = ""
}
