import logging

from odoo import fields, models

from .xmlrpc_client import ConexionRemota, mensaje_error

_logger = logging.getLogger(__name__)


class ConexionIncomel(models.Model):
    _name = 'conexion.incomel.conexion'
    _description = 'Conexiones'
    _order = 'name'
    _rec_name = 'name'

    name = fields.Char(string='Nombre', required=True)
    url = fields.Char(string='URL', required=True)
    db_name = fields.Char(string='DB Name', required=True)
    username = fields.Char(string='Username', required=True)
    api_key = fields.Char(
        string='API Key', required=True,
        groups='conexion_incomel.group_administrador_conexiones')
    campo_visibilidad_crm = fields.Char(
        string='Campo de visibilidad CRM (remoto)', default='x_studio_visible_crmc',
        help='Nombre técnico del campo del sistema remoto que indica si el registro es visible '
             'para el CRM. Se usa en las descargas con «Omitir no visibles para CRM»: se agrega '
             'al dominio que este campo sea Falso.')
    state = fields.Selection(
        [('exitoso', 'Exitoso'), ('fallido', 'Fallido'), ('borrador', 'Borrador')],
        string='Estado conexión', default='borrador', required=True, copy=False)

    def _cliente_remoto(self):
        self.ensure_one()
        return ConexionRemota(self.url, self.db_name, self.username, self.api_key)

    def action_probar_conexion(self):
        self.ensure_one()
        try:
            self._cliente_remoto().autenticar()
            estado, tipo, msg = 'exitoso', 'success', 'Conexión exitosa.'
        except Exception as exc:  # noqa: BLE001 - cualquier fallo de red/protocolo
            estado, tipo = 'fallido', 'danger'
            msg = mensaje_error(exc)
            _logger.info('Conexión INCOMEL %s fallida: %s', self.id, type(exc).__name__)
        self.state = estado
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Probar conexión',
                'message': msg,
                'type': tipo,
                'sticky': tipo == 'danger',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }
