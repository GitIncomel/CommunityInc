"""Importa un producto desde el Odoo de Incomel a partir de su código de barras.

Reutiliza la descarga y el mapeo de campos de la carga de información (parte 8):
`ConexionRemota.descargar` y `conexion.incomel.descarga._preparar_valores`.
Solo lectura en el remoto. Si el producto ya existe aquí (código de barras o referencia
interna) se reutiliza y no se crea ningún duplicado.
"""
import logging

from odoo import api, models
from odoo.exceptions import UserError

from . import mapeo
from .xmlrpc_client import mensaje_error

CLAVE_IMAGEN = '__imagen__'

_logger = logging.getLogger(__name__)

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
    def _incompleto(self, producto, codigo):
        """True si el producto local es el que dejó una importación fallida (nombre = código)."""
        nombre = (producto.name or '').strip()
        return nombre in {(producto.barcode or '').strip(), (producto.default_code or '').strip(),
                          codigo} - {''}

    @api.model
    def _valores_importacion(self, registro, avisos):
        """Valores de create/write locales con el mismo mapeo de la descarga masiva (parte 8)."""
        descarga = self.env['conexion.incomel.descarga'].sudo()
        Producto = self.env['product.product'].sudo()
        registro = dict(registro)
        imagen = registro.pop(CLAVE_IMAGEN, None)
        vals = descarga._preparar_valores(registro, Producto, avisos)
        if not vals.get('name'):
            avisos.add('Nombre: Incomel no devolvió el nombre del producto')
        # El asistente solo ofrece productos vendibles: el producto importado siempre se puede vender.
        vals['sale_ok'] = True
        if imagen:
            vals['image_1920'] = imagen
        resueltos = registro.get(mapeo.CLAVE_MAPEADO) or {}
        for local, *_resto in mapeo.MAPEO_PRODUCTO:
            if local not in resueltos:
                avisos.add('No se encontró en Incomel el campo «%s»'
                           % Producto._fields[local].string)
        return vals

    @api.model
    def importar_producto(self, conexion, codigo):
        """Devuelve (producto local, avisos).

        Crea el producto con todos sus datos si no existe aquí. Si existe pero quedó incompleto
        por una importación anterior (nombre = código), lo completa con los datos de Incomel.
        Un producto local normal se reutiliza tal cual, sin llamar al remoto.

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
            self._verificar_activo(local)
            if not self._incompleto(local, codigo):
                return local, []
            try:
                registro = self._consultar_remoto(conexion, codigo)
            except UserError as exc:
                return local, ['No se pudieron completar los datos del producto: %s'
                               % (exc.args[0] if exc.args else exc)]
            return self._completar_local(local, registro)

        registro = self._consultar_remoto(conexion, codigo)

        descarga = self.env['conexion.incomel.descarga'].sudo()
        Producto = self.env['product.product'].sudo()
        # Puede que el código escrito sea la referencia remota y el código de barras remoto
        # ya exista aquí en otro producto: también se reutiliza (y se completa si quedó vacío).
        local = descarga._buscar_existente(Producto, registro)
        if local:
            self._verificar_activo(local)
            if self._incompleto(local, codigo):
                return self._completar_local(local, registro)
            return local, []

        avisos = set()
        try:
            with self.env.cr.savepoint():
                vals = self._valores_importacion(registro, avisos)
                if not vals.get('name'):
                    vals['name'] = codigo
                producto = Producto.create(vals)
        except Exception as exc:  # noqa: BLE001
            _logger.info('Importar producto INCOMEL: no se pudo crear (%s)', type(exc).__name__)
            raise UserError(
                'Se encontró el producto en Incomel pero no se pudo crear aquí: %s'
                % (getattr(exc, 'args', None) and exc.args[0] or exc)) from exc
        return producto.sudo(False), sorted(avisos)

    @api.model
    def _completar_local(self, local, registro):
        """Actualiza un producto local incompleto con los datos completos de Incomel."""
        avisos = set()
        try:
            with self.env.cr.savepoint():
                vals = self._valores_importacion(registro, avisos)
                if not vals.get('name'):
                    vals.pop('name', None)
                local.sudo().write(vals)
        except Exception as exc:  # noqa: BLE001
            _logger.info('Importar producto INCOMEL: no se pudo completar (%s)', type(exc).__name__)
            raise UserError(
                'Se encontró el producto en Incomel pero no se pudo completar aquí: %s'
                % (getattr(exc, 'args', None) and exc.args[0] or exc)) from exc
        return local, sorted(avisos)

    @api.model
    def _consultar_remoto(self, conexion, codigo):
        """Registro remoto (con el mapeo de campos de Incomel) o error claro en español."""
        try:
            remoto = conexion._cliente_remoto()
            remoto.autenticar()
            lang = conexion._idioma_efectivo(remoto)
            configurados = conexion._campos_remotos_configurados('product.product')
            extras = conexion._campos_remotos_extra('product.template')
            for campo in ('barcode', 'default_code'):
                filas = remoto.descargar(
                    'product.product', [(campo, '=', codigo)], lang=lang or None,
                    configurados=configurados, limite=2, extras=extras)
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
        registro = filas[0]
        tmpl = registro.get('product_tmpl_id')
        if isinstance(tmpl, (list, tuple)) and tmpl:
            try:    # la imagen es opcional: si no hay o falla, se importa sin imagen
                img = remoto.execute('product.template', 'read', [tmpl[0]], fields=['image_1920'])
                if img and img[0].get('image_1920'):
                    registro[CLAVE_IMAGEN] = img[0]['image_1920']
            except Exception:  # noqa: BLE001
                _logger.info('Importar producto INCOMEL: imagen no disponible')
        return registro
