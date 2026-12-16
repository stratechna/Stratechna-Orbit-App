"""Sem avisos de versão do Frappe aos clientes (16-12-2026).

Pedido do Vítor: «cada vez que há actualizações do Frappe aparecem pop-ups a dar conta dessas alterações. Isto não
deve aparecer aos clientes.» O Frappe mostra duas janelas depois de uma imagem nova:

- «Actualizado para uma nova versão» (o registo de alterações de cada app, quando a versão muda para o utilizador);
- «Há actualizações disponíveis» (só a quem gere o sistema).

As duas desligam-se nas Definições do Sistema (`disable_change_log_notification`,
`disable_system_update_notification`). Corre em `after_install` e `after_migrate`, por isso vale para os tenants que
existem e para os que nascerem. Repetível.

As versões das apps de fora só mudam pela base aprovada (docs/ORBIT-VERSOES-FIXAS-E-ENSAIO.md).
"""
import frappe

CAMPOS = ("disable_change_log_notification", "disable_system_update_notification")


def acertar():
    meta = frappe.get_meta("System Settings")
    mudou = False
    for campo in CAMPOS:
        if meta.has_field(campo) and not frappe.db.get_single_value("System Settings", campo):
            frappe.db.set_single_value("System Settings", campo, 1)
            mudou = True
    if mudou:
        frappe.db.commit()
        frappe.clear_cache()
        print("Orbit: avisos de versão do Frappe desligados")
