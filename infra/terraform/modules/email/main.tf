data "aws_region" "current" {}

resource "aws_sesv2_configuration_set" "this" {
  configuration_set_name = var.name

  delivery_options {
    tls_policy = "REQUIRE"
  }

  reputation_options {
    reputation_metrics_enabled = true
  }

  sending_options {
    sending_enabled = true
  }

  suppression_options {
    suppressed_reasons = ["BOUNCE", "COMPLAINT"]
  }
}

# Easy DKIM. The identity stays "pending" until the three CNAME records in the outputs exist in DNS.
# The configuration set is the default for this identity, so the app does not have to name it.
resource "aws_sesv2_email_identity" "this" {
  email_identity         = var.domain
  configuration_set_name = aws_sesv2_configuration_set.this.configuration_set_name

  dkim_signing_attributes {
    next_signing_key_length = "RSA_2048_BIT"
  }
}

resource "aws_sesv2_email_identity_mail_from_attributes" "this" {
  count = var.mail_from_subdomain == "" ? 0 : 1

  email_identity         = aws_sesv2_email_identity.this.email_identity
  mail_from_domain       = "${var.mail_from_subdomain}.${var.domain}"
  behavior_on_mx_failure = "USE_DEFAULT_VALUE"
}

locals {
  dkim_records = [
    for token in aws_sesv2_email_identity.this.dkim_signing_attributes[0].tokens : {
      name  = "${token}._domainkey.${var.domain}"
      type  = "CNAME"
      value = "${token}.dkim.amazonses.com"
    }
  ]

  mail_from_records = var.mail_from_subdomain == "" ? [] : [
    {
      name  = "${var.mail_from_subdomain}.${var.domain}"
      type  = "MX"
      value = "10 feedback-smtp.${data.aws_region.current.region}.amazonses.com"
    },
    {
      name  = "${var.mail_from_subdomain}.${var.domain}"
      type  = "TXT"
      value = "v=spf1 include:amazonses.com ~all"
    },
  ]

  # Not required by SES, but mailbox providers expect a DMARC policy. Start with p=none.
  dmarc_record = {
    name  = "_dmarc.${var.domain}"
    type  = "TXT"
    value = "v=DMARC1; p=none;"
  }
}
