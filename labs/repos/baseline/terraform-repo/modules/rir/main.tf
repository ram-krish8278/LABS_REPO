resource "netbox_rir" "this" {
  name       = var.name
  slug       = var.slug
  is_private = var.is_private
}
