variable "name" {
  description = "Display name of the NetBox RIR."
  type        = string
}

variable "slug" {
  description = "Stable slug of the NetBox RIR."
  type        = string
}

variable "is_private" {
  description = "Whether the NetBox RIR is private."
  type        = bool
}
