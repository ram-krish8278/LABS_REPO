resource "netbox_aggregate" "this" {
  prefix    = var.cidr
  rir_id    = var.rir_id
  tenant_id = var.tenant_id
}
