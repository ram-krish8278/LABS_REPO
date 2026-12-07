variable "tenant_name" {
  description = "Name of the NetBox tenant that owns the IPAM records."
  type        = string
  default     = null
}

variable "tenant_slug" {
  description = "Slug of the NetBox tenant."
  type        = string
  default     = null
}

variable "rir_name" {
  description = "Name of the private RIR for the aggregate."
  type        = string
  default     = null
}

variable "rir_slug" {
  description = "Slug of the private RIR."
  type        = string
  default     = null
}

variable "aggregate_cidr" {
  description = "CIDR of the aggregate created in the private RIR."
  type        = string
  default     = null

  validation {
    condition = alltrue([
      for value in [var.tenant_name, var.tenant_slug, var.rir_name, var.rir_slug] :
      (value == null) == (var.aggregate_cidr == null)
    ])
    error_message = "Set tenant_name, tenant_slug, rir_name, rir_slug, and aggregate_cidr together."
  }
}

variable "site_name" {
  description = "Name of the NetBox site managed by this configuration."
  type        = string
  default     = null

  validation {
    condition     = var.site_name != null || length(var.prefixes) == 0
    error_message = "Set site_name before adding prefixes."
  }
}

variable "site_slug" {
  description = "URL-friendly slug of the managed NetBox site."
  type        = string
  default     = "day4-lab"
}

variable "prefixes" {
  description = "Named prefixes inside the lab aggregate."
  type = map(object({
    cidr    = string
    purpose = string
  }))
  default = {}
}

variable "addresses" {
  description = "Named IP addresses, DNS names, and optional inventory metadata."
  type = map(object({
    address  = string
    dns_name = string
    purpose  = string
    metadata = optional(object({
      cloud_tag        = string
      environment_tag  = string
      source_reference = string
    }))
  }))
  default = {}
}

variable "ip_address_custom_fields" {
  description = "Additional values for custom fields already defined on IP addresses in the target NetBox."
  type        = map(string)
  default     = {}
}
