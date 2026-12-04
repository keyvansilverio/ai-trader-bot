variable "compartment_ocid" {
  description = "OCID do compartment (ou tenancy OCID raiz) onde os recursos Always Free serão criados"
  type        = string
}

variable "region" {
  description = "Região OCI Home Region (ex: sa-saopaulo-1, us-ashburn-1)"
  type        = string
  default     = "sa-saopaulo-1"
}

variable "config_file_profile" {
  description = "Nome do profile em ~/.oci/config criado via oci session authenticate ou oci setup config"
  type        = string
  default     = "ai-trader"
}

variable "auth_type" {
  description = "Modo de autenticação do provider OCI: SecurityToken (oci session authenticate) ou ApiKey"
  type        = string
  default     = "SecurityToken"
}

variable "project_name" {
  description = "Prefixo identificador dos recursos do AI Trader Bot"
  type        = string
  default     = "ai-trader"
}

variable "deployment_mode" {
  description = "Topologia Always Free: ampere_single (1x VM.Standard.A1.Flex ARM64) ou micro_single (1x VM.Standard.E2.1.Micro AMD64 fallback)"
  type        = string
  default     = "ampere_single"

  validation {
    condition     = contains(["ampere_single", "micro_single"], var.deployment_mode)
    error_message = "deployment_mode deve ser 'ampere_single' ou 'micro_single'."
  }
}

variable "availability_domain_index" {
  description = "Índice do Availability Domain na região (0, 1 ou 2)"
  type        = number
  default     = 0
}

variable "instance_ocpus" {
  description = "Quantidade de OCPUs Ampere A1 quando deployment_mode = ampere_single"
  type        = number
  default     = 2
}

variable "instance_memory_in_gbs" {
  description = "Memória RAM em GB para Ampere A1 quando deployment_mode = ampere_single"
  type        = number
  default     = 12
}

variable "boot_volume_size_in_gbs" {
  description = "Tamanho do Boot Volume da VM em GB (mínimo 50 GB)"
  type        = number
  default     = 50
}

variable "data_volume_size_in_gbs" {
  description = "Tamanho do Block Volume dedicado /data/ai-trader em GB quando deployment_mode = ampere_single"
  type        = number
  default     = 100
}

variable "ssh_public_key_path" {
  description = "Caminho da chave pública SSH autorizada na VM"
  type        = string
  default     = "~/.ssh/id_ed25519.pub"
}

variable "ssh_allowed_cidr" {
  description = "Bloco CIDR permitido para acesso SSH (substitua pelo seu IP público /32 no terraform.tfvars)"
  type        = string
  default     = "203.0.113.0/32"
}
