import json
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from .xmlrpc_client import mensaje_error

_logger = logging.getLogger(__name__)

# Campos que nunca se cargan aunque vengan en el JSON.
CAMPOS_IGNORADOS = {
    'id', 'create_uid', 'create_date', 'write_uid', 'write_date',
    '__last_update', 'display_name',
}


class DescargaIncomel(models.Model):
    _name = 'conexion.incomel.descarga'
    _description = 'Descarga de información'
    _order = 'id desc'
    _rec_name = 'name'

    name = fields.Char(string='Nombre', required=True)
    conexion_id = fields.Many2one(
        'conexion.incomel.conexion', string='Conexión', required=True, ondelete='restrict')
    model_id = fields.Many2one('ir.model', string='Modelo', ondelete='cascade')
    # Nombre técnico del modelo elegido: el widget de dominio lo usa para mostrar sus campos.
    model_name = fields.Char(related='model_id.model', string='Nombre técnico del modelo',
                             readonly=True)
    domain = fields.Char(string='Dominio', default='[]')
    state = fields.Selection(
        [('borrador', 'Borrador'), ('fallida', 'Conexión Fallida'),
         ('obtenido', 'Datos obtenidos'), ('cargado', 'Datos cargados')],
        string='Estado', default='borrador', required=True, copy=False)
    fecha_descarga = fields.Datetime(string='Fecha de descarga', copy=False)
    # Desviación: el requerimiento indica Char; un JSON grande no cabe de forma útil en Char.
    resultado = fields.Text(string='Resultado', copy=False)
    descarga_recurrente = fields.Boolean(
        string='¿Descarga recurrente?', default=False,
        help='Si está marcada, la acción programada «Descarga recurrente» descarga y carga '
             'la información de este registro cada vez que se ejecuta.')

    @api.onchange('model_id')
    def _onchange_model_id(self):
        # El dominio anterior pertenece a otro modelo: se reinicia.
        self.domain = '[]'

    # ------------------------------------------------------------------ descarga
    def _dominio_lista(self):
        self.ensure_one()
        from ast import literal_eval
        try:
            dom = literal_eval(self.domain or '[]')
        except (ValueError, SyntaxError) as exc:
            raise UserError('El dominio no es válido.') from exc
        if not isinstance(dom, (list, tuple)):
            raise UserError('El dominio no es válido.')
        return list(dom)

    def _descargar(self):
        """Descarga los datos del remoto y actualiza estado/resultado. Devuelve True si salió bien."""
        self.ensure_one()
        if not self.model_id:
            raise UserError('Seleccione el modelo a descargar.')
        dom = self._dominio_lista()
        try:
            datos = self.conexion_id._cliente_remoto().descargar(self.model_id.model, dom)
            self.write({
                'resultado': json.dumps(datos, ensure_ascii=False),
                'state': 'obtenido',
                'fecha_descarga': fields.Datetime.now(),
            })
            return True
        except Exception as exc:  # noqa: BLE001
            _logger.info('Descarga INCOMEL %s fallida: %s', self.id, type(exc).__name__)
            self.write({'resultado': mensaje_error(exc), 'state': 'fallida'})
            return False

    def action_descargar(self):
        self.ensure_one()
        if self.state not in ('borrador', 'fallida'):
            raise UserError('Solo se puede descargar en estado Borrador o Conexión Fallida.')
        self._descargar()
        return True

    # --------------------------------------------------------------------- carga
    def _preparar_valores(self, registro, modelo, avisos):
        """Convierte un registro remoto en valores de create() locales."""
        campos = modelo._fields
        vals = {}
        for nombre, valor in registro.items():
            campo = campos.get(nombre)
            if nombre in CAMPOS_IGNORADOS or campo is None:
                continue
            if not campo.store or campo.compute or campo.readonly or campo.type in (
                    'binary', 'one2many', 'many2many', 'properties'):
                continue
            if campo.type == 'many2one':
                if not valor:
                    continue
                nombre_rel = valor[1] if isinstance(valor, (list, tuple)) and len(valor) > 1 else None
                encontrado = False
                if nombre_rel:
                    res = self.env[campo.comodel_name].name_search(
                        nombre_rel, operator='=', limit=1)
                    if res:
                        vals[nombre] = res[0][0]
                        encontrado = True
                if not encontrado:
                    avisos.add('%s: no se encontró «%s»' % (campo.string, nombre_rel))
                continue
            if valor is False and campo.type != 'boolean':
                continue
            vals[nombre] = valor
        return vals

    def _cargar(self):
        """Crea los registros locales a partir de «resultado». Devuelve (cantidad, avisos).

        Todo o nada: si un registro falla se revierte la carga completa.
        """
        self.ensure_one()
        try:
            registros = json.loads(self.resultado or '[]')
        except ValueError as exc:
            raise UserError('El campo Resultado no contiene datos válidos.') from exc
        if not isinstance(registros, list):
            raise UserError('El campo Resultado no contiene datos válidos.')
        if self.model_id.model not in self.env:
            raise UserError('El modelo %s no existe en este sistema.' % self.model_id.model)
        modelo = self.env[self.model_id.model]
        avisos = set()
        try:
            with self.env.cr.savepoint():
                for registro in registros:
                    modelo.create(self._preparar_valores(registro, modelo, avisos))
        except Exception as exc:  # noqa: BLE001
            raise UserError('No se pudo cargar la información; no se creó ningún registro. %s' % exc)
        self.state = 'cargado'
        return len(registros), avisos

    def action_cargar(self):
        self.ensure_one()
        if self.state != 'obtenido':
            raise UserError('Solo se puede cargar cuando el estado es Datos obtenidos.')
        cantidad, avisos = self._cargar()
        mensaje = 'Se crearon %s registros.' % cantidad
        if avisos:
            mensaje += ' Campos sin relacionar: %s.' % '; '.join(sorted(avisos))
        _logger.info('Carga INCOMEL %s: %s', self.id, mensaje)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Cargar información',
                'message': mensaje,
                'type': 'success',
                'sticky': bool(avisos),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    # ---------------------------------------------------------------------- cron
    def _procesar_recurrente(self):
        """Descarga y carga este registro. Lanza excepción si algo falla."""
        self.ensure_one()
        if not self._descargar():
            # _descargar ya dejó el error en resultado/estado
            return False
        self._cargar()
        return True

    @api.model
    def _cron_descarga_recurrente(self):
        """Acción programada: descarga y carga cada registro marcado como recurrente.

        Cada registro va en su propio savepoint: un fallo no detiene a los demás y
        el error queda en su campo Resultado y su estado.
        """
        registros = self.search([('descarga_recurrente', '=', True)])
        ok = 0
        for rec in registros:
            try:
                with self.env.cr.savepoint():
                    if rec._procesar_recurrente():
                        ok += 1
            except Exception as exc:  # noqa: BLE001
                _logger.info('Descarga recurrente INCOMEL %s fallida: %s',
                             rec.id, type(exc).__name__)
                rec.write({'resultado': mensaje_error(exc), 'state': 'fallida'})
        _logger.info('Descarga recurrente INCOMEL: %s de %s registros procesados.',
                     ok, len(registros))
        return True
