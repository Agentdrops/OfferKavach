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
  description = "How many tagged images to keep per repository. Untagged images are not counted; they expire after untagged_expiry_days."
  type        = number
  default     = 20

  validation {
    condition     = floor(var.keep_tagged_images) == var.keep_tagged_images && var.keep_tagged_images >= 1
    error_message = "keep_tagged_images must be a whole number of at least 1."
  }
}

variable "untagged_expiry_days" {
  description = "Days after which an untagged image is removed."
  type        = number
  default     = 7

  validation {
    condition     = floor(var.untagged_expiry_days) == var.untagged_expiry_days && var.untagged_expiry_days >= 1
    error_message = "untagged_expiry_days must be a whole number of at least 1."
  }
}
