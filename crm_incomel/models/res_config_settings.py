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

    def set_values(self):
        for rec in self:
            if rec.crm_incomel_activar_conexion and not rec.crm_incomel_conexion_id:
                raise ValidationError('Seleccione la conexión para activar la conexión con Incomel.')
        return super().set_values()
