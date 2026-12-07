variable "cidr" {
  description = "Network in CIDR notation."
  type        = string
}

variable "rir_id" {
  description = "ID of the NetBox RIR for the aggregate."
  type        = number
}

variable "tenant_id" {
  description = "ID of the NetBox tenant that owns the aggregate."
  type        = number
}
