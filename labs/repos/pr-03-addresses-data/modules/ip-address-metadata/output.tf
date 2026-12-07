output "tag_slugs" {
  description = "Created tag slugs by input key."
  value       = { for key, tag in netbox_tag.classification : key => tag.slug }
}

output "source_field_name" {
  description = "Name of the custom field in the NetBox API."
  value       = netbox_custom_field.source_reference.name
}
