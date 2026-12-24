"""Importa un producto desde el Odoo de Incomel a partir de su código de barras.

Reutiliza la descarga y el mapeo de campos de la carga de información (parte 8):
`ConexionRemota.descargar` y `conexion.incomel.descarga._preparar_valores`.
Solo lectura en el remoto. Si el producto ya existe aquí (código de barras o referencia
interna) se reutiliza y no se crea ningún duplicado.
"""
import logging

from odoo import api, models
from odoo.exceptions import UserError

from .xmlrpc_client import mensaje_error

_logger = logging.getLogger(__name__)

# Campos del producto remoto que no se copian: la variante local debe crear su propia plantilla
# (si no, el nombre de la plantilla remota podría enlazar un producto nuevo a una plantilla local).
CAMPOS_NO_COPIAR = ('product_tmpl_id', 'product_variant_ids', 'product_variant_id')


class ImportadorIncomel(models.AbstractModel):
    _name = 'conexion.incomel.importador'
    _description = 'Importar producto desde Incomel'

    @api.model
    def _producto_local(self, codigo):
        """Producto local (incluye archivados) con ese código de barras o referencia interna."""
        Producto = self.env['product.product'].with_context(active_test=False)
        for campo in ('barcode', 'default_code'):
            res = Producto.search([(campo, '=', codigo)], order='active desc, id', limit=1)
            if res:
                return res
        return Producto.browse()

    @api.model
    def _verificar_activo(self, producto):
        if not producto.active:
            raise UserError(
                'El producto «%s» ya existe pero está archivado. Desarchívelo para poder '
                'usarlo.' % producto.display_name)
        return producto

    @api.model
    def importar_producto(self, conexion, codigo):
        """Devuelve (producto local, avisos). Crea el producto solo si no existe aquí.

        `conexion`: registro de conexión (con permisos de lectura de la clave, p. ej. con sudo).
        """
        codigo = (codigo or '').strip()
        if not codigo:
            raise UserError('Escriba el código de barras del producto que desea consultar.')
        if not conexion:
            raise UserError('No hay una conexión con Incomel configurada. Pida a un '
                            'administrador que la configure en CRM > Configuración > '
                            'Conexión Incomel.')
        local = self._producto_local(codigo)
        if local:
            return self._verificar_activo(local), []

        registro = self._consultar_remoto(conexion, codigo)

        descarga = self.env['conexion.incomel.descarga'].sudo()
        Producto = self.env['product.product'].sudo()
        # Puede que el código escrito sea la referencia remota y el código de barras remoto
        # ya exista aquí en otro producto: también se reutiliza.
        local = descarga._buscar_existente(Producto, registro)
        if local:
            return self._verificar_activo(local), []

        avisos = set()
        for campo in CAMPOS_NO_COPIAR:
            registro.pop(campo, None)
        try:
            with self.env.cr.savepoint():
                vals = descarga._preparar_valores(registro, Producto, avisos)
                if not vals.get('name'):
                    vals['name'] = registro.get('name') or codigo
                producto = Producto.create(vals)
        except Exception as exc:  # noqa: BLE001
            _logger.info('Importar producto INCOMEL: no se pudo crear (%s)', type(exc).__name__)
            raise UserError(
                'Se encontró el producto en Incomel pero no se pudo crear aquí: %s'
                % (getattr(exc, 'args', None) and exc.args[0] or exc)) from exc
        return producto.sudo(False), sorted(avisos)

    @api.model
    def _consultar_remoto(self, conexion, codigo):
        """Registro remoto (con el mapeo de campos de Incomel) o error claro en español."""
        try:
            remoto = conexion._cliente_remoto()
            remoto.autenticar()
            lang = conexion._idioma_efectivo(remoto)
            configurados = conexion._campos_remotos_configurados('product.product')
            for campo in ('barcode', 'default_code'):
                filas = remoto.descargar(
                    'product.product', [(campo, '=', codigo)], lang=lang or None,
                    configurados=configurados, limite=2)
                if filas:
                    break
        except Exception as exc:  # noqa: BLE001
            _logger.info('Importar producto INCOMEL: conexión fallida (%s)', type(exc).__name__)
            raise UserError(
                'No se pudo consultar Incomel. Revise la conexión e intente de nuevo. '
                'Detalle: %s' % mensaje_error(exc)) from exc
        if not filas:
            raise UserError(
                'No se encontró en Incomel ningún producto con el código «%s». '
                'Revise que el código de barras esté bien escrito.' % codigo)
        if len(filas) > 1:
            raise UserError(
                'En Incomel hay más de un producto con el código «%s». Pida que lo corrijan '
                'o agregue el producto como «Producto existente».' % codigo)
        return filas[0]
