output "identity_arn" {
  value = aws_sesv2_email_identity.this.arn
}

output "configuration_set_name" {
  value = aws_sesv2_configuration_set.this.configuration_set_name
}

output "configuration_set_arn" {
  value = aws_sesv2_configuration_set.this.arn
}

output "dkim_records" {
  description = "CNAME records to add to DNS so SES can verify the domain and sign mail."
  value       = local.dkim_records
}

output "mail_from_records" {
  description = "MX and SPF records for the custom MAIL FROM domain (empty when not used)."
  value       = local.mail_from_records
}

output "dmarc_record" {
  description = "Suggested DMARC record. Add it unless the domain already has one."
  value       = local.dmarc_record
}
