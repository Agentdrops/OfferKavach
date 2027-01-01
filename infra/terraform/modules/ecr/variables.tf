variable "name" {
  description = "Prefix for repository names; repositories are named <name>/<repository>."
  type        = string
}

variable "repositories" {
  type    = set(string)
  default = ["backend", "frontend"]
}

variable "image_tag_mutability" {
  description = "MUTABLE or IMMUTABLE. Immutable is safer once every deploy uses a unique tag such as the git SHA."
  type        = string
  default     = "IMMUTABLE"
}

variable "keep_tagged_images" {
  description = "How many tagged images to keep per repository."
  type        = number
  default     = 20
}

variable "untagged_expiry_days" {
  type    = number
  default = 7
}
