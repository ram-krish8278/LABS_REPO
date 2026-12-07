resource "netbox_ip_address" "this" {
  ip_address  = var.address
  dns_name    = var.dns_name
  status      = "active"
  description = "NEXORA-D04-TERRAFORM: ${var.purpose}"
  tenant_id   = var.tenant_id

  tags = var.metadata == null ? null : toset([
    var.metadata.cloud_tag,
    var.metadata.environment_tag,
  ])
  custom_fields = var.metadata == null ? null : {
    (var.metadata.source_field) = var.metadata.source_reference
  }
}
