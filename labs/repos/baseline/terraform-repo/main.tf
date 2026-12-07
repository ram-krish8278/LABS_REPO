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

