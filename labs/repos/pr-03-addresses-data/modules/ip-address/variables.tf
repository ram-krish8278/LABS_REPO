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
  description = "Resolved NetBox cloud and environment tag slugs."
  type = object({
    cloud_tag       = string
    environment_tag = string
  })
  default = null
}

variable "custom_fields" {
  description = "Custom field names and values to write on this IP address."
  type        = map(string)
  default     = {}
}
