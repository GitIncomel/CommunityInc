from odoo import fields, models
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Se guardan en ir.config_parameter: un único ajuste global del sistema (no por
    # compañía), sin agregar columnas a res.company y legible con sudo desde el botón.
    crm_incomel_activar_conexion = fields.Boolean(
        string='Activar conexión', config_parameter='crm_incomel.activar_conexion')
    crm_incomel_conexion_id = fields.Many2one(
        'conexion.incomel.conexion', string='Conexión',
        config_parameter='crm_incomel.conexion_id')
    crm_incomel_api_url = fields.Char(
        string='URL API disponibilidad', config_parameter='crm_incomel.api_url',
        groups='base.group_system',
        help='Si se deja vacía se usa la URL de la conexión seguida de /api/v1.')
    crm_incomel_api_user = fields.Char(
        string='Usuario API', config_parameter='crm_incomel.api_user',
        groups='base.group_system')
    crm_incomel_api_password = fields.Char(
        string='Clave API', config_parameter='crm_incomel.api_password',
        groups='base.group_system')

    crm_incomel_campo_linea_almacen = fields.Char(
        string='Campo remoto: almacén de la línea', groups='base.group_system',
        config_parameter='crm_incomel.campo_linea_almacen',
        help='Nombre técnico del campo «Almacen» en las líneas de la orden de Incomel. '
             'Vacío: se detecta solo.')
    crm_incomel_campo_linea_chasis = fields.Char(
        string='Campo remoto: chasis de la línea', groups='base.group_system',
        config_parameter='crm_incomel.campo_linea_chasis',
        help='Nombre técnico del campo «Chasis» en las líneas de la orden de Incomel. '
             'Vacío: se detecta solo.')
    crm_incomel_campo_netfinance = fields.Char(
        string='Campo remoto: Nro Autorización Netfinance', groups='base.group_system',
        config_parameter='crm_incomel.campo_netfinance_orden',
        help='Nombre técnico del campo de autorización en la pestaña «NetFinance Conexion» '
             'de la orden de Incomel. Vacío: se detecta solo.')
    crm_incomel_palabra_credito = fields.Char(
        string='Palabra de la lista de crédito', groups='base.group_system',
        config_parameter='crm_incomel.palabra_lista_credito',
        help='Texto que debe contener el nombre de la lista de precios para mostrar el '
             'Nro Autorización Netfinance. Vacío: CRÉDITO.')

    def action_probar_api_disponibilidad(self):
        """Prueba la API con lo escrito en pantalla (aunque aún no se haya guardado)."""
        self.ensure_one()
        return self.env['crm.lead'].with_context(
            incomel_api_override={'url': self.crm_incomel_api_url,
                                  'user': self.crm_incomel_api_user,
                                  'password': self.crm_incomel_api_password}
        ).action_probar_api_disponibilidad()

    def set_values(self):
        for rec in self:
            if rec.crm_incomel_activar_conexion and not rec.crm_incomel_conexion_id:
                raise ValidationError('Seleccione la conexión para activar la conexión con Incomel.')
        return super().set_values()
