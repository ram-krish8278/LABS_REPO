resource "netbox_site" "this" {
  name   = var.name
  slug   = var.slug
  status = "active"
}
