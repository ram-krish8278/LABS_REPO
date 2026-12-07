output "foundation" {
  description = "NetBox IDs for the tenant, RIR, and aggregate."
  value = var.aggregate_cidr == null ? null : {
    tenant_id    = module.tenant[0].id
    rir_id       = module.rir[0].id
    aggregate_id = module.aggregate[0].id
  }
}

output "site_id" {
  description = "NetBox ID of the managed site in this instance."
  value       = one(module.site[*].id)
}

output "prefix_ids" {
  description = "NetBox IDs by reserved prefix key."
  value       = { for key, prefix in module.prefix : key => prefix.id }
}

