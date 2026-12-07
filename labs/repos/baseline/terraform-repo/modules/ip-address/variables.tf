variable "address" {
  type = string
}

variable "dns_name" {
  type = string
}

variable "purpose" {
  type = string
}

variable "tenant_id" {
  type = number
}

variable "metadata" {
  description = "Resolved NetBox tag slugs, custom field name, and inventory source reference."
  type = object({
    cloud_tag        = string
    environment_tag  = string
    source_field     = string
    source_reference = string
  })
  default = null
}
