resource "netbox_tenant" "this" {
  name = var.name
  slug = var.slug
}
