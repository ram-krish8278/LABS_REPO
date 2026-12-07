resource "netbox_tag" "classification" {
  for_each = var.tags

  name         = each.value
  slug         = each.key
  object_types = ["ipam.ipaddress"]
}

resource "netbox_custom_field" "source_reference" {
  name         = "cloud_source_reference"
  label        = "Cloud source reference"
  type         = "text"
  object_types = ["ipam.ipaddress"]
}
