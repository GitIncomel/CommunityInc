import logging

from odoo import api, fields, models

from . import mapeo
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
    state = fields.Selection(
        [('exitoso', 'Exitoso'), ('fallido', 'Fallido'), ('borrador', 'Borrador')],
        string='Estado conexión', default='borrador', required=True, copy=False)

    idioma_remoto = fields.Char(
        string='Idioma de los nombres', default=mapeo.IDIOMA_DEFECTO,
        help='Código del idioma en que se piden los nombres al sistema remoto (por defecto es_GT, '
             'español de Guatemala). Si no está activo allá se prueban los alternos del parámetro '
             'del sistema «%s» (por defecto es_ES, es_419).' % mapeo.PARAM_IDIOMA_ALTERNOS)

    def _idioma_efectivo(self, remoto):
        """Idioma a usar en las lecturas remotas: el configurado o el primer alterno activo."""
        self.ensure_one()
        param = self.env['ir.config_parameter'].sudo().get_param(mapeo.PARAM_IDIOMA_ALTERNOS)
        alternos = [c for c in (param or '').split(',') if c.strip()] if param else list(
            mapeo.IDIOMAS_ALTERNOS)
        return mapeo.elegir_idioma(remoto.idiomas_activos(), self.idioma_remoto, alternos)

    @api.model
    def _campos_remotos_configurados(self, modelo):
        """{campo_local: nombre_remoto} fijados en parámetros del sistema para este modelo."""
        params = self.env['ir.config_parameter'].sudo()
        res = {}
        for local, *_resto in mapeo.MAPEOS.get(modelo, ()):
            valor = (params.get_param(mapeo.PARAM_PREFIJO + local) or '').strip()
            if valor:
                res[local] = valor
        return res

    @api.model
    def _campos_remotos_extra(self, modelo):
        """Campos remotos adicionales a leer (parámetro `conexion_incomel.campos_extra.<modelo>`,
        nombres separados por coma). Para campos propios que se quieran traer en la descarga."""
        valor = self.env['ir.config_parameter'].sudo().get_param(
            mapeo.PARAM_CAMPOS_EXTRA + modelo) or ''
        return [c.strip() for c in valor.split(',') if c.strip()]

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
