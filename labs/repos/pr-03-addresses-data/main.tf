module "tenant" {
  source = "./modules/tenant"
  count  = var.aggregate_cidr == null ? 0 : 1

  name = var.tenant_name
  slug = var.tenant_slug
}

module "rir" {
  source = "./modules/rir"
  count  = var.aggregate_cidr == null ? 0 : 1

  name       = var.rir_name
  slug       = var.rir_slug
  is_private = true
}

module "aggregate" {
  source = "./modules/aggregate"
  count  = var.aggregate_cidr == null ? 0 : 1

  cidr      = var.aggregate_cidr
  rir_id    = module.rir[0].id
  tenant_id = module.tenant[0].id
}

module "site" {
  source = "./modules/site"
  count  = var.site_name == null ? 0 : 1

  name = var.site_name
  slug = var.site_slug
}

module "prefix" {
  source   = "./modules/reserved-prefix"
  for_each = var.prefixes

  cidr      = each.value.cidr
  purpose   = each.value.purpose
  site_id   = module.site[0].id
  tenant_id = module.tenant[0].id
}

module "ip_address_metadata" {
  source = "./modules/ip-address-metadata"

  tags = {
    aws     = "AWS"
    azure   = "AZURE"
    nonprod = "NONPROD"
    prod    = "PROD"
  }
}

module "address" {
  source   = "./modules/ip-address"
  for_each = var.addresses

  address   = each.value.address
  dns_name  = each.value.dns_name
  purpose   = each.value.purpose
  tenant_id = module.tenant[0].id

  metadata = each.value.metadata == null ? null : {
    cloud_tag       = module.ip_address_metadata.tag_slugs[each.value.metadata.cloud_tag]
    environment_tag = module.ip_address_metadata.tag_slugs[each.value.metadata.environment_tag]
  }

  # Include verified defaults for existing fields on the target instance.
  custom_fields = merge(var.ip_address_custom_fields, each.value.metadata == null ? {} : {
    (module.ip_address_metadata.source_field_name) = each.value.metadata.source_reference
  })

  # NetBox derives parent prefixes from address containment.
  depends_on = [module.prefix]
}

