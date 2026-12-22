"""19.0.1.4.0: se quitó el ajuste «Enviar almacén a la API» (el almacén se envía siempre).

El ajuste vivía en ir.config_parameter (no era una columna): se borra el parámetro viejo.
Idempotente.
"""


def migrate(cr, version):
    cr.execute("DELETE FROM ir_config_parameter WHERE key = 'crm_incomel.enviar_almacen'")
