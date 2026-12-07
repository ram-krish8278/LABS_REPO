resource "netbox_prefix" "this" {
  prefix      = var.cidr
  status      = "reserved"
  description = "NEXORA-D04-TERRAFORM: ${var.purpose}"
  site_id     = var.site_id
  tenant_id   = var.tenant_id
}
