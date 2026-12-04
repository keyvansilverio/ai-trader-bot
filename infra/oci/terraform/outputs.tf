output "availability_domain" {
  description = "Availability Domain selecionado para a instância e volume"
  value       = local.ad_name
}

output "deployment_mode" {
  description = "Modo de deploy ativo (ampere_single ou micro_single)"
  value       = var.deployment_mode
}

output "app_public_ip" {
  description = "IP público da VM (Caddy + API)"
  value       = var.deployment_mode == "ampere_single" ? oci_core_instance.app[0].public_ip : oci_core_instance.app_micro[0].public_ip
}

output "app_private_ip" {
  description = "IP privado na VCN da VM"
  value       = var.deployment_mode == "ampere_single" ? oci_core_instance.app[0].private_ip : oci_core_instance.app_micro[0].private_ip
}

output "ssh_command" {
  description = "Comando SSH para conectar na VM"
  value       = "ssh -i ~/.ssh/id_ed25519 ubuntu@${var.deployment_mode == "ampere_single" ? oci_core_instance.app[0].public_ip : oci_core_instance.app_micro[0].public_ip}"
}

output "nip_io_domain" {
  description = "Domínio automático nip.io para TLS Let's Encrypt com Caddy"
  value       = "${var.deployment_mode == "ampere_single" ? oci_core_instance.app[0].public_ip : oci_core_instance.app_micro[0].public_ip}.nip.io"
}

output "backup_bucket_name" {
  description = "Bucket Object Storage para backups criptografados do SQLite"
  value       = oci_objectstorage_bucket.backups.name
}

output "object_storage_namespace" {
  description = "Namespace Object Storage da tenancy OCI"
  value       = data.oci_objectstorage_namespace.ns.namespace
}
