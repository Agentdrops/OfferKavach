variable "name" {
  description = "Queue name. The dead-letter queue is named <name>-dlq."
  type        = string
}

variable "visibility_timeout_seconds" {
  description = "How long a received job stays hidden. Must be longer than the slowest investigation."
  type        = number
  default     = 900
}

variable "max_receive_count" {
  description = "Deliveries before SQS moves a job to the dead-letter queue. Keep it above the worker's own attempt limit (offerkavach.worker.loop.MAX_ATTEMPTS, 4) so the worker can mark the alert failed first."
  type        = number
  default     = 5

  validation {
    condition = (
      floor(var.max_receive_count) == var.max_receive_count
      && var.max_receive_count >= 5
      && var.max_receive_count <= 1000
    )
    error_message = "max_receive_count must be a whole number from 5 to 1000: the worker needs its fourth delivery to mark an alert failed before SQS moves the job to the dead-letter queue."
  }
}

variable "message_retention_seconds" {
  type    = number
  default = 345600 # 4 days
}

variable "dlq_message_retention_seconds" {
  type    = number
  default = 1209600 # 14 days, the maximum
}

variable "oldest_message_alarm_seconds" {
  description = "Alarm when the oldest waiting job is older than this."
  type        = number
  default     = 3600
}

variable "alarm_actions" {
  description = "SNS topic ARNs notified when an alarm fires or clears."
  type        = list(string)
  default     = []
}
