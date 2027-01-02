import hashlib
import logging
import re
import time
import unicodedata

import requests
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape as _e

from odoo.addons.conexion_incomel.models.xmlrpc_client import mensaje_error

_logger = logging.getLogger(__name__)

PARAM_ACTIVA = 'crm_incomel.activar_conexion'
PARAM_CONEXION = 'crm_incomel.conexion_id'
PARAM_API_URL = 'crm_incomel.api_url'
PARAM_API_USER = 'crm_incomel.api_user'
PARAM_API_PASSWORD = 'crm_incomel.api_password'
PARAM_CAMPO_LINEA_ALMACEN = 'crm_incomel.campo_linea_almacen'
PARAM_CAMPO_LINEA_CHASIS = 'crm_incomel.campo_linea_chasis'
PARAM_CAMPO_NETFINANCE = 'crm_incomel.campo_netfinance_orden'
PARAM_PALABRA_CREDITO = 'crm_incomel.palabra_lista_credito'
PALABRA_CREDITO = 'CREDITO'
# Odoo puede añadir la moneda al nombre mostrado, aunque name sea «Predeterminado».
DOMINIO_LISTA_PERMITIDA = [
    '!', '|', ('name', '=ilike', 'Predeterminado'),
    ('name', '=ilike', 'Predeterminado (GTQ)'),
]
# Nombres técnicos probables en el sale.order / sale.order.line de Incomel (Odoo 17, campos Studio).
# Se usa el primero que exista; si ninguno, se busca por la etiqueta del campo. Se pueden fijar
# en CRM > Configuración > Conexión Incomel (parámetros del sistema crm_incomel.campo_*).
CANDIDATOS_LINEA_ALMACEN = ('warehouses_id', 'x_studio_almacen', 'x_almacen', 'x_studio_almacen_id', 'almacen_id',
                            'warehouse_id')
CANDIDATOS_LINEA_CHASIS = ('x_studio_chasis', 'x_chasis', 'x_studio_numero_chasis', 'chasis',
                           'numero_chasis', 'x_studio_chasis_1')
CANDIDATOS_NETFINANCE = ('char_autorization_netfinance', 'x_studio_nro_autorizacion_netfinance', 'x_studio_nro_autorizacion',
                         'x_studio_numero_autorizacion_netfinance', 'x_nro_autorizacion_netfinance',
                         'nro_autorizacion_netfinance', 'x_studio_autorizacion_netfinance')
API_TIMEOUT = 20
PRUEBA_TIMEOUT = 8  # segundos, solo para el botón «Probar conexión»
_TOKEN_CACHE = {}  # (url, usuario, hash de la clave) -> (token, vence_en); solo en memoria


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    pricelist_id = fields.Many2one(
        'product.pricelist', string='Lista de precios', check_company=True,
        compute='_compute_pricelist_id', store=True, readonly=False, tracking=True,
        domain="['!', '|', ('name', '=ilike', 'Predeterminado'), "
               "('name', '=ilike', 'Predeterminado (GTQ)'), "
               "'|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    # Solo viaja con el formulario; create/write consumen la confirmación sin almacenarla.
    incomel_confirmacion_lista = fields.Char(copy=False)
    currency_id = fields.Many2one(
        'res.currency', string='Moneda', related='pricelist_id.currency_id',
        store=True, readonly=True)
    almacen_id = fields.Many2one(
        'stock.warehouse', string='Almacén', check_company=True, tracking=True, copy=False,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    numero_lead = fields.Char(
        string='Número de lead', readonly=True, copy=False, index=True, tracking=True,
        help='Número consecutivo que se asigna al crear la oportunidad. '
             'Se envía a Incomel al confirmar la venta.')
    netfinance_auth = fields.Char(
        string='Nro Autorización Netfinance', copy=False, tracking=True,
        help='Solo aplica cuando la lista de precios es CRÉDITO (GTQ). Se envía a Incomel '
             'al confirmar la venta.')
    es_lista_credito = fields.Boolean(
        string='Lista de precios de crédito', compute='_compute_es_lista_credito',
        help='Verdadero si el nombre de la lista de precios contiene «CRÉDITO» '
             '(sin importar mayúsculas ni tildes).')
    estado_venta = fields.Selection(
        [('borrador', 'Borrador'), ('confirmado', 'Confirmado'), ('fallido', 'Fallido')],
        string='Estado de la Venta', default='borrador', copy=False, tracking=True, index=True,
        help='Borrador: aún no se envía. Confirmado: la orden se creó en Incomel y los datos '
             'enviados ya no se pueden editar. Fallido: el último envío dio error (ver el mensaje).')
    error_envio = fields.Text(
        string='Error del último envío', readonly=True, copy=False,
        help='Mensaje de error del último envío fallido a Incomel.')
    line_ids = fields.One2many('crm.lead.line', 'lead_id', string='Líneas de la venta', copy=False)
    amount_untaxed_lines = fields.Monetary(
        string='Base imponible', compute='_compute_amount_lines', currency_field='currency_id')
    amount_total_lines = fields.Monetary(
        string='Total', compute='_compute_amount_lines', currency_field='currency_id')
    conexion_incomel_activa = fields.Boolean(compute='_compute_conexion_incomel_activa')
    remote_order_id = fields.Integer(string='ID de la orden en Incomel', readonly=True, copy=False)
    remote_order_name = fields.Char(string='Orden de venta en Incomel', readonly=True, copy=False)

    # Datos que se envían a Incomel: quedan bloqueados cuando la venta está Confirmada.
    _CAMPOS_ENVIADOS = ('partner_id', 'pricelist_id', 'almacen_id', 'netfinance_auth',
                        'user_id', 'line_ids', 'numero_lead')

    @staticmethod
    def _normalizar(texto):
        texto = unicodedata.normalize('NFKD', texto or '')
        return ''.join(c for c in texto if not unicodedata.combining(c)).upper().strip()

    @api.depends('pricelist_id.name')
    def _compute_es_lista_credito(self):
        palabra = self._normalizar(
            self.env['ir.config_parameter'].sudo().get_param(PARAM_PALABRA_CREDITO)
            or PALABRA_CREDITO)
        for lead in self:
            lead.es_lista_credito = bool(
                lead.pricelist_id and palabra in self._normalizar(lead.pricelist_id.name))

    @api.model
    def _incomel_lista_prohibida(self, lista):
        return bool(lista and self._normalizar(lista.name) in
                    ('PREDETERMINADO', 'PREDETERMINADO (GTQ)'))

    @api.model
    def _incomel_validar_lista(self, lista, requerida=False):
        if self._incomel_lista_prohibida(lista):
            raise UserError('La lista de precios Predeterminado (GTQ) no está permitida. '
                            'Seleccione otra lista de precios.')
        if requerida and not lista:
            raise UserError('Seleccione la lista de precios de la oportunidad antes de agregar productos.')

    @api.model
    def _incomel_lista_valida_compania(self, lista, company):
        return bool(lista and lista.active and not self._incomel_lista_prohibida(lista)
                    and (not lista.company_id or lista.company_id == company))

    @api.model
    def _incomel_lista_asignada_contacto(self, partner, company):
        # La propiedad efectiva puede ser un valor por defecto de Odoo, aunque el
        # contacto no tenga ninguna tarifa específica seleccionada.
        return partner.with_company(company).specific_property_product_pricelist

    @api.onchange('partner_id', 'company_id')
    def _onchange_incomel_confirmacion_lista(self):
        self.incomel_confirmacion_lista = False

    @api.model
    def incomel_comparar_listas_contacto(self, partner_id, company_id, pricelist_id):
        """Datos y nombres reales para el diálogo; no modifica ningún registro."""
        company = self.env['res.company'].browse(company_id) if company_id else self.env.company
        if company not in self.env.companies:
            raise UserError('La compañía de la oportunidad no está habilitada para el usuario.')
        partner = self.env['res.partner'].browse(partner_id).exists()
        lista = self.env['product.pricelist'].browse(pricelist_id).exists()
        if not partner or not lista:
            raise UserError('El contacto o la lista de precios ya no existe.')
        partner.check_access('read')
        lista.check_access('read')
        self._incomel_validar_lista(lista, requerida=True)
        if not lista.active or (lista.company_id and lista.company_id != company):
            raise UserError('Seleccione una lista de precios activa de la compañía.')
        actual = self._incomel_lista_asignada_contacto(partner, company)
        if actual:
            actual.check_access('read')
        permitida = self._incomel_lista_valida_compania(actual, company)
        return {
            'diferentes': actual != lista,
            'contacto': partner.display_name,
            'actual': {'id': actual.id, 'display_name': actual.display_name} if actual else False,
            'actual_permitida': permitida,
            'seleccionada': {'id': lista.id, 'display_name': lista.display_name},
            'confirmacion': '%s:%s:%s:%s' % (partner.id, company.id, lista.id, actual.id or 0),
        }

    def _incomel_aplicar_confirmacion_lista(self, confirmacion):
        """Aplica la decisión expresa al guardar, respetando permisos del contacto."""
        self.ensure_one()
        if self.remote_order_id or self.estado_venta == 'confirmado':
            raise UserError('No se puede actualizar la lista de una venta confirmada.')
        company = self.company_id or self.env.company
        if not self.partner_id or not self.pricelist_id:
            raise UserError('Vuelva a seleccionar la lista de precios con el contacto asignado.')
        datos = self.incomel_comparar_listas_contacto(
            self.partner_id.id, company.id, self.pricelist_id.id)
        if confirmacion != datos['confirmacion']:
            # Si otro usuario ya dejó la lista solicitada, no hay nada que actualizar.
            esperado = '%s:%s:%s:' % (self.partner_id.id, company.id, self.pricelist_id.id)
            if not datos['diferentes'] and isinstance(confirmacion, str) and confirmacion.startswith(esperado):
                return
            raise UserError('El contacto, la compañía o su lista de precios cambió. '
                            'Vuelva a seleccionar la lista para confirmar la actualización.')
        if datos['diferentes']:
            self.partner_id.with_company(company).write({
                'specific_property_product_pricelist': self.pricelist_id.id,
            })

    def _incomel_sincronizar_lista_contacto(self, cambio_explicito=False):
        """Sin líneas: asignación inicial o cambio explícito de tarifa, al guardar."""
        self.ensure_one()
        if not self.partner_id or not self.pricelist_id or self.remote_order_id or self.estado_venta == 'confirmado':
            return
        company = self.company_id or self.env.company
        actual = self._incomel_lista_asignada_contacto(self.partner_id, company)
        if not cambio_explicito and self._incomel_lista_valida_compania(actual, company):
            return
        if not self._incomel_lista_valida_compania(self.pricelist_id, company):
            return
        if actual != self.pricelist_id:
            self.partner_id.with_company(company).write({
                'specific_property_product_pricelist': self.pricelist_id.id,
            })

    def _incomel_sin_lineas_al_guardar_lista(self, vals):
        """Permite cambiar la tarifa si las líneas existentes se eliminan en este guardado."""
        self.ensure_one()
        if not self.line_ids:
            return True
        restantes = set(self.line_ids.ids)
        for comando in vals.get('line_ids') or []:
            operacion = comando[0]
            if operacion in (2, 3):  # DELETE / UNLINK
                restantes.discard(comando[1])
            elif operacion == 5:  # CLEAR
                restantes.clear()
            elif operacion == 6:  # SET
                if comando[2]:
                    return False
                restantes.clear()
            elif operacion != 1:  # CREATE / LINK: no mezclar con la eliminación
                return False
        return not restantes

    def _incomel_confirmacion_ya_aplicada(self, confirmacion, vals):
        """Un reenvío del formulario no es una nueva actualización de la tarifa."""
        self.ensure_one()
        company = self.company_id or self.env.company
        if not self.partner_id or not self.pricelist_id:
            return False
        if (('partner_id' in vals and vals['partner_id'] != self.partner_id.id)
                or ('company_id' in vals and (vals['company_id'] or self.env.company.id) != company.id)
                or ('pricelist_id' in vals and vals['pricelist_id'] != self.pricelist_id.id)):
            return False
        prefijo = '%s:%s:%s:' % (self.partner_id.id, company.id, self.pricelist_id.id)
        return (isinstance(confirmacion, str) and confirmacion.startswith(prefijo)
                and self._incomel_lista_asignada_contacto(self.partner_id, company) == self.pricelist_id)

    def write(self, vals):
        vals = dict(vals)
        confirmacion = vals.pop('incomel_confirmacion_lista', False)
        # Odoo puede llamar write sobre un recordset vacío durante operaciones internas.
        if not self:
            return super().write(vals)
        if confirmacion:
            if len(self) != 1:
                raise UserError('Confirme la lista de precios de una oportunidad a la vez.')
            if self._incomel_confirmacion_ya_aplicada(confirmacion, vals):
                confirmacion = False
            elif (self.remote_order_id or self.estado_venta == 'confirmado'
                    or not self._incomel_sin_lineas_al_guardar_lista(vals)):
                # Dejar el motivo exacto en el log para distinguir líneas reales de una
                # venta que ya tiene una orden remota, aunque el formulario esté en borrador.
                _logger.warning('CRM Incomel: confirmación de lista bloqueada: lead=%s, '
                                'lineas=%s, estado=%s, orden_remota=%s',
                                self.id, len(self.line_ids), self.estado_venta, self.remote_order_id)
                raise UserError('La lista de precios del contacto solo se puede actualizar '
                                'desde una oportunidad sin líneas de venta y no confirmada. '
                                '(Líneas guardadas: %s; estado: %s; orden en Incomel: %s).'
                                % (len(self.line_ids), self.estado_venta, self.remote_order_id or 'ninguna'))
        cambios = self.browse()
        if 'pricelist_id' in vals:
            nueva = vals['pricelist_id'] or False
            cambios = self.filtered(lambda l: l.pricelist_id.id != nueva)
            bloqueadas = cambios.filtered(lambda l: l.remote_order_id
                                          or l.estado_venta == 'confirmado'
                                          or not l._incomel_sin_lineas_al_guardar_lista(vals))
            if bloqueadas:
                raise UserError('No se puede cambiar la lista de precios mientras tenga líneas '
                                'de venta o la venta esté confirmada.')
            if cambios:
                self._incomel_validar_lista(self.env['product.pricelist'].browse(nueva))
        if 'almacen_id' in vals:
            nuevo_almacen = vals['almacen_id'] or False
            bloqueadas = self.filtered(
                lambda l: l.line_ids and l.almacen_id.id != nuevo_almacen)
            if bloqueadas:
                raise UserError(
                    'No se puede cambiar el almacén de la oportunidad mientras tenga líneas '
                    'de venta. Elimine todas las líneas antes de cambiarlo (oportunidad %s).'
                    % ', '.join(bloqueadas.mapped('display_name')))
        if not self.env.context.get('incomel_forzar') and any(c in vals for c in self._CAMPOS_ENVIADOS):
            bloqueadas = self.filtered(lambda l: l.estado_venta == 'confirmado')
            if bloqueadas:
                raise UserError(
                    'La venta ya está Confirmada en Incomel: los datos enviados no se pueden '
                    'modificar (oportunidad %s).' % ', '.join(bloqueadas.mapped('display_name')))
        # No sincronizar por una edición ajena a las tarifas ni por force_save
        # cuando ya hay productos. La operación y la tarifa del cliente son atómicas.
        candidatas = self.filtered(lambda l: not l.remote_order_id
                                   and l.estado_venta != 'confirmado'
                                   and l._incomel_sin_lineas_al_guardar_lista(vals))
        revisar = candidatas if any(k in vals for k in ('partner_id', 'company_id', 'pricelist_id')) else self.browse()
        if not confirmacion and not revisar:
            return super().write(vals)
        with self.env.cr.savepoint():
            resultado = super().write(vals)
            if confirmacion:
                self._incomel_aplicar_confirmacion_lista(confirmacion)
            else:
                for lead in revisar:
                    lead._incomel_sincronizar_lista_contacto(cambio_explicito=lead in cambios)
        return resultado

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [dict(vals) for vals in vals_list]
        confirmaciones = [vals.pop('incomel_confirmacion_lista', False) for vals in vals_list]
        for vals in vals_list:
            if vals.get('pricelist_id'):
                self._incomel_validar_lista(self.env['product.pricelist'].browse(vals['pricelist_id']))
            if not vals.get('numero_lead'):
                vals['numero_lead'] = self.env['ir.sequence'].sudo().next_by_code(
                    'crm.lead.incomel') or False
        with self.env.cr.savepoint():
            leads = super().create(vals_list)
            for lead, vals, confirmacion in zip(leads, vals_list, confirmaciones):
                if confirmacion:
                    lead._incomel_aplicar_confirmacion_lista(confirmacion)
                elif not lead.line_ids:
                    lead._incomel_sincronizar_lista_contacto(cambio_explicito=bool(vals.get('pricelist_id')))
        return leads

    @api.depends('partner_id', 'company_id')
    def _compute_pricelist_id(self):
        for lead in self:
            if lead.line_ids or lead.remote_order_id or lead.estado_venta == 'confirmado':
                # No modificar la lista por un cambio de contacto/compañía con líneas.
                continue
            if lead.partner_id:
                company = lead.company_id or self.env.company
                partner = lead.partner_id.with_company(company)
                asignada = lead._incomel_lista_asignada_contacto(partner, company)
                if lead._incomel_lista_valida_compania(asignada, company):
                    lead.pricelist_id = asignada
                elif lead._incomel_lista_valida_compania(lead.pricelist_id, company):
                    # Sin tarifa propia válida: mantener la que ya eligió el vendedor.
                    continue
                else:
                    lista = partner.property_product_pricelist
                    lead.pricelist_id = (lista if lead._incomel_lista_valida_compania(lista, company) else False)
            elif not lead.pricelist_id or lead._incomel_lista_prohibida(lead.pricelist_id):
                # Sin contacto, sugerir la primera lista permitida de la compañía.
                lead.pricelist_id = lead._incomel_lista_predeterminada()

    def _incomel_lista_predeterminada(self):
        """Lista de precios por defecto de la compañía (la primera por secuencia) o vacío."""
        self.ensure_one()
        compania = self.company_id or self.env.company
        return self.env['product.pricelist'].search(
            DOMINIO_LISTA_PERMITIDA + [('company_id', 'in', [False, compania.id])],
            order='sequence, id', limit=1)

    @api.depends('line_ids.price_subtotal', 'line_ids.price_total')
    def _compute_amount_lines(self):
        for lead in self:
            lead.amount_untaxed_lines = sum(lead.line_ids.mapped('price_subtotal'))
            lead.amount_total_lines = sum(lead.line_ids.mapped('price_total'))

    def _compute_conexion_incomel_activa(self):
        activa = self._conexion_incomel_activa()
        for lead in self:
            lead.conexion_incomel_activa = activa

    # ------------------------------------------------------------ configuración
    @api.model
    def _conexion_incomel_activa(self):
        params = self.env['ir.config_parameter'].sudo()
        return bool(params.get_param(PARAM_ACTIVA)) and bool(self._conexion_incomel_id())

    @api.model
    def _conexion_incomel_id(self):
        valor = self.env['ir.config_parameter'].sudo().get_param(PARAM_CONEXION)
        return int(valor) if valor and valor.isdigit() else 0

    def _conexion_incomel(self):
        """Conexión configurada (sudo: la API Key solo la leen los administradores)."""
        if not self._conexion_incomel_activa():
            raise UserError(
                'La conexión con Incomel está desactivada. Actívela en '
                'CRM > Configuración > Conexión Incomel.')
        conexion = self.env['conexion.incomel.conexion'].sudo().browse(
            self._conexion_incomel_id()).exists()
        if not conexion:
            raise UserError('La conexión configurada para Incomel ya no existe. '
                            'Revise CRM > Configuración > Conexión Incomel.')
        return conexion

    # ------------------------------------------------- disponibilidad (adaptador)
    @api.model
    def _incomel_api_config(self):
        """(url, usuario, clave) de la API de disponibilidad. Lee con sudo; nunca se registra."""
        params = self.env['ir.config_parameter'].sudo()
        # El botón «Probar conexión» pasa lo escrito en pantalla (aún sin guardar).
        prueba = self.env.context.get('incomel_api_override') or {}
        url = ((prueba.get('url') if prueba else params.get_param(PARAM_API_URL)) or '').strip()
        if not url:
            conexion = self._conexion_incomel()
            url = '%s/api/v1' % (conexion.url or '').strip().rstrip('/')
        url = url.rstrip('/')
        usuario = ((prueba.get('user') if prueba else params.get_param(PARAM_API_USER)) or '').strip()
        clave = (prueba.get('password') if prueba else params.get_param(PARAM_API_PASSWORD)) or ''
        if not url.lower().startswith(('http://', 'https://')):
            raise UserError('La URL de la API de disponibilidad no es válida. '
                            'Revise CRM > Configuración > Conexión Incomel.')
        if not usuario or not clave:
            raise UserError('Faltan el usuario o la clave de la API de disponibilidad. '
                            'Complételos en CRM > Configuración > Conexión Incomel.')
        return url, usuario, clave

    @api.model
    def _incomel_api_token(self, url, usuario, clave, forzar=False):
        """Token Bearer en memoria del proceso; se renueva 60 s antes de vencer."""
        clave_cache = (url, usuario, hashlib.sha256(clave.encode()).hexdigest())
        ahora = time.time()
        if not forzar:
            guardado = _TOKEN_CACHE.get(clave_cache)
            if guardado and guardado[1] > ahora:
                return guardado[0]
        try:
            resp = requests.post(
                '%s/token' % url, data={'username': usuario, 'password': clave},
                timeout=API_TIMEOUT)
        except requests.RequestException as exc:
            _logger.info('CRM Incomel: error de red al pedir token (%s)', type(exc).__name__)
            raise UserError('No se pudo conectar con la API de disponibilidad de Incomel. '
                            'Intente de nuevo en unos minutos.')
        if resp.status_code in (400, 401, 403):
            raise UserError('La API de disponibilidad rechazó el usuario o la clave. '
                            'Revise CRM > Configuración > Conexión Incomel.')
        if resp.status_code != 200:
            raise UserError('La API de disponibilidad no pudo iniciar sesión (código %s).'
                            % resp.status_code)
        try:
            datos = resp.json()
            token = datos['access_token']
            vigencia = float(datos.get('expires_in') or 0)
        except (ValueError, KeyError, TypeError):
            raise UserError('La API de disponibilidad respondió algo inesperado al iniciar sesión.')
        _TOKEN_CACHE[clave_cache] = (token, ahora + vigencia - 60)
        return token

    @api.model
    def action_probar_api_disponibilidad(self):
        """Prueba las credenciales de la API de disponibilidad (botón en los ajustes del CRM).

        Hace POST /token (inicio de sesión) y luego GET /ubicaciones con el token, la consulta
        autenticada más barata del contrato. Nunca muestra la clave.
        """
        def aviso(msg, tipo):
            return {'type': 'ir.actions.client', 'tag': 'display_notification',
                    'params': {'title': 'Probar conexión', 'message': msg, 'type': tipo,
                               'sticky': tipo == 'danger'}}

        try:
            url, usuario, clave = self._incomel_api_config()
        except UserError as exc:
            return aviso(exc.args[0], 'danger')
        try:
            resp = requests.post(
                '%s/token' % url, data={'username': usuario, 'password': clave},
                timeout=PRUEBA_TIMEOUT)
            if resp.status_code != 200:
                if resp.status_code in (400, 401, 403):
                    return aviso('Usuario o clave incorrectos (código %s).' % resp.status_code,
                                 'danger')
                return aviso('La API no pudo iniciar sesión (código %s).' % resp.status_code,
                             'danger')
            try:
                token = resp.json()['access_token']
            except (ValueError, KeyError, TypeError):
                return aviso('La API respondió algo inesperado al iniciar sesión.', 'danger')
            resp = requests.get(
                '%s/ubicaciones' % url, headers={'Authorization': 'Bearer %s' % token},
                timeout=PRUEBA_TIMEOUT)
        except requests.Timeout:
            return aviso('La API no respondió a tiempo (más de %s segundos).' % PRUEBA_TIMEOUT,
                         'danger')
        except requests.RequestException as exc:
            _logger.info('CRM Incomel: prueba de API fallida (%s)', type(exc).__name__)
            return aviso('No se pudo conectar con la API. Revise la URL.', 'danger')
        if resp.status_code == 200:
            return aviso('Conexión exitosa: la API aceptó el usuario y la clave (código 200).',
                         'success')
        return aviso('El inicio de sesión funcionó, pero la API respondió con el código %s.'
                     % resp.status_code, 'warning')

    @staticmethod
    def _incomel_nombre_lista(nombre):
        """Quita el sufijo de moneda « (GTQ)» del final del nombre de la lista local."""
        return re.sub(r'\s*\([A-Za-z]{3}\)\s*$', '', nombre or '').strip()

    def _incomel_get_precio_ubicaciones(self, pricelist, barcode, qty, almacen=None):
        """ÚNICO punto de conexión con la API de Incomel (GET /precio_producto_ubicaciones).

        `almacen`: código del almacén de referencia. Se envía a la API (la API lo exige: sin él
        responde 422, 27-12), pero el asistente ya no filtra por él: muestra todas las ubicaciones
        que devuelva la API, con el almacén de referencia primero.

        Salida:
            {'price': float,
             'ubicaciones': [{'almacen_codigo': str, 'almacen_nombre': str,
                              'disponible': float, 'precio': float, 'chasis': str,
                              'chasis_lista': [str, ...]}, ...]}
        """
        self._incomel_validar_lista(pricelist, requerida=True)
        url, usuario, clave = self._incomel_api_config()
        params = {
            'lista_precio': self._incomel_nombre_lista(pricelist.name),
            'codigo_barras': barcode,
            'cantidad': qty,
        }
        if almacen:
            params['almacen'] = almacen
        resp = None
        for intento in (1, 2):
            token = self._incomel_api_token(url, usuario, clave, forzar=intento == 2)
            try:
                resp = requests.get(
                    '%s/precio_producto_ubicaciones' % url, params=params,
                    headers={'Authorization': 'Bearer %s' % token}, timeout=API_TIMEOUT)
            except requests.RequestException as exc:
                _logger.info('CRM Incomel: error de red en disponibilidad (%s)', type(exc).__name__)
                raise UserError('No se pudo conectar con la API de disponibilidad de Incomel. '
                                'Intente de nuevo en unos minutos.')
            if resp.status_code != 401:
                break
        if resp.status_code == 401:
            raise UserError('La API de disponibilidad rechazó la sesión. '
                            'Revise el usuario y la clave en CRM > Configuración > Conexión Incomel.')
        if resp.status_code == 404:
            raise UserError(self._incomel_detalle(resp) or
                            'Incomel no encontró el producto o la lista de precios.')
        if resp.status_code != 200:
            raise UserError(self._incomel_detalle(resp) or
                            'La API de disponibilidad respondió con un error (código %s).'
                            % resp.status_code)
        try:
            datos = resp.json()
        except ValueError:
            raise UserError('La API de disponibilidad respondió algo que no se pudo leer.')
        precio_general = datos.get('precio') or 0.0
        return {
            'price': precio_general,
            'ubicaciones': [{
                'almacen_codigo': fila.get('codigo_corto_ubicacion') or '',
                'almacen_nombre': fila.get('ubicacion') or '',
                'disponible': fila.get('stock') or 0.0,
                'precio': fila.get('precio') if fila.get('precio') is not None else precio_general,
                # La API manda «numeros_chasis» (lista) solo para ciertos productos.
                'chasis': ', '.join(str(c) for c in (fila.get('numeros_chasis') or []) if c),
                'chasis_lista': [str(c) for c in (fila.get('numeros_chasis') or []) if c],
            } for fila in datos.get('result') or []],
        }

    @staticmethod
    def _incomel_detalle(resp):
        """Mensaje «detail» de la API (en español) para mostrarlo al usuario."""
        try:
            detalle = resp.json().get('detail')
        except (ValueError, AttributeError):
            return ''
        if isinstance(detalle, str):
            return detalle
        if isinstance(detalle, list):
            # 422 de validación: [{'loc': [...], 'msg': ...}, ...]
            partes = []
            for d in detalle:
                if isinstance(d, dict):
                    campo = '.'.join(str(x) for x in (d.get('loc') or [])[1:])
                    partes.append(('%s: %s' % (campo, d.get('msg'))) if campo else str(d.get('msg')))
            if partes:
                return 'La API de disponibilidad rechazó la consulta: %s' % '; '.join(partes)
        return ''

    def action_abrir_disponibilidad_incomel(self):
        self.ensure_one()
        self._conexion_incomel()  # error claro si está desactivada
        self._incomel_validar_lista(self.pricelist_id, requerida=True)
        if not self.almacen_id:
            raise UserError('Seleccione el almacén en la oportunidad antes de agregar productos.')
        return {
            'type': 'ir.actions.act_window',
            'name': 'Agregar producto',
            'res_model': 'crm.lead.disponibilidad.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_lead_id': self.id},
        }

    # ------------------------------------------------------ confirmar la venta
    @staticmethod
    def _buscar_uno(remoto, modelo, dominios, etiqueta):
        """Busca en el remoto con una lista de dominios en orden de preferencia.

        Devuelve el id del primer dominio con exactamente un resultado. Si un dominio
        devuelve varios, es ambiguo y se detiene con un error claro.
        """
        for dominio in dominios:
            ids = remoto.execute(modelo, 'search', dominio, limit=2)
            if len(ids) > 1:
                raise UserError(
                    'Hay más de un %s en Incomel que coincide con «%s». '
                    'Corrija los datos para que sea único.' % (etiqueta, dominio[0][2]))
            if ids:
                return ids[0]
        return False

    @api.model
    def _incomel_buscar_lote(self, remoto, modelo, nombre, producto_remoto):
        """Lote/serie (chasis) en el remoto. Prueba, en orden: nombre exacto y producto,
        nombre exacto, y lo mismo sin distinguir mayúsculas. Incluye lotes archivados y
        de cualquier compañía del usuario remoto. Devuelve el id o False."""
        contexto = {'active_test': False}
        for operador in ('=', '=ilike'):
            for dominio in ([('name', operador, nombre), ('product_id', '=', producto_remoto)],
                            [('name', operador, nombre)]):
                ids = remoto.execute(modelo, 'search', dominio, limit=2, context=contexto)
                if len(ids) > 1:
                    raise UserError(
                        'Hay más de un chasis «%s» en Incomel que coincide. '
                        'Corrija los datos para que sea único.' % nombre)
                if ids:
                    return ids[0]
        return False

    def _incomel_campo_chasis_linea(self, campos_linea):
        params = self.env['ir.config_parameter'].sudo()
        return self._incomel_campo_remoto(
            campos_linea, (params.get_param(PARAM_CAMPO_LINEA_CHASIS) or '').strip(),
            CANDIDATOS_LINEA_CHASIS, lambda e: 'CHASIS' in e, tipos=('char', 'text', 'many2one'))

    @staticmethod
    def _incomel_texto_valor(valor):
        """Valor leído del remoto en texto: many2one [id, nombre] → «nombre (id)»."""
        if isinstance(valor, (list, tuple)) and len(valor) == 2:
            return '%s (id %s)' % (valor[1], valor[0])
        return str(valor) if valor else ''

    def _incomel_verificar_chasis(self, remoto, orden_id, valores, avisos, diag=None):
        """Lee la orden creada y comprueba que cada línea con chasis lo tenga. Si quedó
        vacío lo vuelve a escribir; si aun así queda vacío, lo anota en `avisos`. Nunca
        interrumpe: la orden ya existe en Incomel. `diag` (dict) recibe, por línea, el
        valor leído del remoto (`leido`) para la nota de diagnóstico."""
        diag = diag if diag is not None else {}
        try:
            campos_linea = remoto.execute(
                'sale.order.line', 'fields_get', attributes=['type', 'string', 'relation'])
            campo = self._incomel_campo_chasis_linea(campos_linea)
            if not campo:
                return
            esperados = [l[2].get(campo) for l in valores.get('order_line', [])]
            orden = remoto.execute('sale.order', 'read', [orden_id], fields=['order_line'])
            ids = sorted((orden[0].get('order_line') or []) if orden else [])
            diag['lineas_remotas'] = len(ids)
            for pos, (id_linea, esperado) in enumerate(zip(ids, esperados)):
                if not esperado:
                    continue
                leido = remoto.execute('sale.order.line', 'read', [id_linea], fields=[campo])
                valor = leido[0].get(campo) if leido else False
                reescrito = False
                if not valor:
                    reescrito = True
                    remoto.execute('sale.order.line', 'write', [id_linea], {campo: esperado})
                    leido = remoto.execute('sale.order.line', 'read', [id_linea], fields=[campo])
                    valor = leido[0].get(campo) if leido else False
                    if not valor:
                        avisos.append('Chasis (no quedó guardado en la línea de Incomel)')
                for d in diag.get('lineas', []):
                    if d.get('posicion') == pos:
                        d['id_remoto'] = id_linea
                        d['leido'] = self._incomel_texto_valor(valor)
                        d['reescrito'] = reescrito
        except Exception as exc:  # noqa: BLE001 - la orden ya se creó
            _logger.info('CRM Incomel: oportunidad %s, no se pudo verificar el chasis: %s',
                         self.id, type(exc).__name__)
            avisos.append('Chasis (no se pudo comprobar en Incomel)')
            diag['error_verificacion'] = type(exc).__name__

    def _incomel_nota_chasis(self, diag):
        """Nota interna (HTML, en español) con lo que pasó con los chasis. '' si no hay chasis."""
        lineas = diag.get('lineas') or []
        campo = diag.get('campo')
        if not lineas and not diag.get('sin_campo'):
            return ''
        partes = ['<p><b>Diagnóstico de chasis en la orden de Incomel</b></p>']
        if not campo:
            partes.append(
                '<p>No se encontró en las líneas de venta de Incomel un campo para el chasis, '
                'por eso no se envió. Campos de la línea que parecen servir (nombre técnico, '
                'etiqueta, tipo): %s. Elija el correcto en Ajustes (campo de chasis de la línea).</p>'
                % (self._incomel_lista_html(diag.get('candidatos')) or 'ninguno encontrado'))
        else:
            partes.append('<p>Campo usado: <code>%s</code> (tipo en Incomel: %s%s).</p>' % (
                _e(campo), _e(diag.get('tipo') or '?'),
                ' → %s' % _e(diag['relacion']) if diag.get('relacion') else ''))
            if diag.get('campo_configurado') and not diag.get('campo_configurado_existe'):
                partes.append(
                    '<p>El campo configurado en Ajustes «<code>%s</code>» no existe en las líneas '
                    'de Incomel; se usó el detectado automáticamente. Campos parecidos: %s.</p>'
                    % (_e(diag['campo_configurado']),
                       self._incomel_lista_html(diag.get('candidatos')) or 'ninguno'))
            items = []
            for d in lineas:
                items.append(
                    '<li>%s — chasis: <b>%s</b>; enviado: %s; leído de Incomel después de crear: %s</li>'
                    % (_e(d.get('producto') or ''), _e(d.get('chasis') or ''),
                       _e(d.get('enviado') or 'nada'),
                       _e(d.get('leido') or 'vacío') + (
                           ' (hubo que volver a escribirlo)' if d.get('reescrito') else '')
                       if 'leido' in d else 'no se pudo leer'))
            partes.append('<ul>%s</ul>' % ''.join(items))
            if diag.get('error_verificacion'):
                partes.append('<p>No se pudo terminar la lectura de la orden en Incomel (%s).</p>'
                              % _e(diag['error_verificacion']))
            if any(d.get('leido') == '' or 'leido' not in d for d in lineas if d.get('chasis')):
                partes.append(
                    '<p>Si el valor leído está vacío, Incomel no conservó el chasis en ese campo. '
                    'Campos parecidos en la línea: %s.</p>'
                    % (self._incomel_lista_html(diag.get('candidatos')) or 'ninguno'))
        return ''.join(partes)

    @staticmethod
    def _incomel_lista_html(candidatos):
        return ', '.join('<code>%s</code> (%s, %s)' % (_e(n), _e(e), _e(t))
                         for n, e, t in (candidatos or []))

    def _incomel_candidatos_chasis(self, campos_linea):
        """Campos de la línea remota cuyo nombre o etiqueta contiene chasis/lot/serie/vin."""
        claves = ('CHASIS', 'LOT', 'SERIE', 'VIN')
        res = []
        for nombre, info in sorted(campos_linea.items()):
            texto = '%s %s' % (self._normalizar(nombre), self._normalizar(info.get('string') or ''))
            if any(k in texto for k in claves):
                res.append((nombre, info.get('string') or '', info.get('type') or ''))
        return res

    def _incomel_nit_vendedor(self):
        """NIT del vendedor: `vat` del contacto del usuario (res.users.partner_id).

        Si está vacío y existe hr.employee (módulo Empleados instalado), se usa la
        identificación del empleado ligado al usuario. Devuelve '' si no hay ninguno.
        """
        usuario = self.user_id
        if not usuario:
            return ''
        nit = (usuario.partner_id.vat or '').strip()
        if not nit and 'hr.employee' in self.env:
            empleado = self.env['hr.employee'].sudo().search(
                [('user_id', '=', usuario.id)], limit=1)
            nit = (empleado.identification_id or '').strip() if empleado else ''
        return nit

    def _incomel_almacen_orden(self):
        """Almacén local a nivel de la orden (una sola orden, cada línea lleva el suyo).
        Es el de la oportunidad si está definido y alguna línea lo usa (o no hay líneas con
        almacén); si no, el de la primera línea."""
        self.ensure_one()
        lineas = self.line_ids.sorted(lambda l: (l.sequence, l.id)).filtered('warehouse_id')
        if self.almacen_id and (not lineas or self.almacen_id in lineas.mapped('warehouse_id')):
            return self.almacen_id
        return lineas[:1].warehouse_id or self.env['stock.warehouse']

    @classmethod
    def _incomel_campo_remoto(cls, campos, configurado, candidatos, etiqueta_ok, tipos=None):
        """Nombre del campo remoto: el configurado, el primer candidato que exista o el
        primero cuya etiqueta cumpla `etiqueta_ok` (texto normalizado). '' si no hay."""
        for nombre in ([configurado] if configurado else []) + list(candidatos):
            if nombre in campos:
                return nombre
        for nombre, info in sorted(campos.items()):
            if tipos and info.get('type') not in tipos:
                continue
            if etiqueta_ok(cls._normalizar(info.get('string') or '')):
                return nombre
        return ''

    def _incomel_campo_netfinance(self, campos_orden):
        param = self.env['ir.config_parameter'].sudo().get_param(PARAM_CAMPO_NETFINANCE)
        return self._incomel_campo_remoto(
            campos_orden, (param or '').strip(), CANDIDATOS_NETFINANCE,
            lambda e: 'AUTORIZ' in e and 'NETFINANCE' in e, tipos=('char', 'text'))

    def _incomel_datos_extra_orden(self, remoto):
        """Datos adicionales de la orden (campos personalizados del Odoo de Incomel).

        Solo se envían los campos que existen en el remoto; devuelve (valores, faltantes).
        """
        deseados = {
            'x_studio_oportunidad_crm': self.numero_lead or '',
            'x_studio_vendedor_crm': self.user_id.name or '',
            'x_studio_nit_vendendor_crm': self._incomel_nit_vendedor(),
        }
        campos = remoto.execute('sale.order', 'fields_get', attributes=['type', 'string'])
        valores = {k: v for k, v in deseados.items() if v and k in campos}
        faltantes = [k for k, v in deseados.items() if v and k not in campos]
        # «Nro Autorización Netfinance»: solo con lista de crédito y con valor.
        auth = (self.netfinance_auth or '').strip()
        if self.es_lista_credito and auth:
            campo = self._incomel_campo_netfinance(campos)
            if campo:
                valores[campo] = auth
            else:
                faltantes.append('Nro Autorización Netfinance')
        return valores, faltantes

    def _preparar_orden_remota(self, remoto, avisos=None, diag=None):
        """Resuelve cliente, lista de precios y productos en el remoto. No crea nada.

        `avisos` (lista) recibe los campos que no se pudieron enviar. No se guarda en el
        registro: Odoo no permite atributos libres en los recordsets.
        """
        self.ensure_one()
        if avisos is None:
            avisos = []
        if not self.partner_id:
            raise UserError('Seleccione el cliente de la oportunidad antes de confirmar la venta.')
        self._incomel_validar_lista(self.pricelist_id, requerida=True)
        if not self.line_ids:
            raise UserError('Agregue al menos una línea en la pestaña «Líneas de la venta».')
        partner = self.partner_id.commercial_partner_id
        dominios = []
        if partner.vat:
            dominios.append([('vat', '=', partner.vat)])
        dominios.append([('name', '=', partner.name)])
        partner_remoto = self._buscar_uno(remoto, 'res.partner', dominios, 'cliente')
        if not partner_remoto:
            raise UserError(
                'No se encontró el cliente «%s» en Incomel (se busca por NIT/identificación '
                'y luego por nombre exacto). No se creó ninguna orden.' % partner.name)
        lista_remota = self._buscar_uno(
            remoto, 'product.pricelist', [[('name', '=', self.pricelist_id.name)]],
            'lista de precios')
        if not lista_remota:
            raise UserError(
                'No se encontró la lista de precios «%s» en Incomel. No se creó ninguna orden.'
                % self.pricelist_id.name)
        almacen = self._incomel_almacen_orden()
        almacen_remoto = False
        if almacen:
            dominios = []
            if almacen.code:
                dominios.append([('code', '=', almacen.code)])
            dominios.append([('name', '=', almacen.name)])
            almacen_remoto = self._buscar_uno(remoto, 'stock.warehouse', dominios, 'almacén')
            if not almacen_remoto:
                raise UserError(
                    'No se encontró el almacén «%s» en Incomel (se busca por código y luego por '
                    'nombre exacto). No se creó ninguna orden.' % almacen.display_name)
        campos_linea = remoto.execute(
            'sale.order.line', 'fields_get', attributes=['type', 'string', 'relation'])
        params = self.env['ir.config_parameter'].sudo()
        campo_alm = self._incomel_campo_remoto(
            campos_linea, (params.get_param(PARAM_CAMPO_LINEA_ALMACEN) or '').strip(),
            CANDIDATOS_LINEA_ALMACEN, lambda e: 'ALMACEN' in e,
            tipos=('many2one', 'char'))
        campo_chasis = self._incomel_campo_chasis_linea(campos_linea)
        if diag is not None:
            configurado = (params.get_param(PARAM_CAMPO_LINEA_CHASIS) or '').strip()
            diag.update({
                'campo': campo_chasis, 'lineas': [],
                'tipo': campos_linea[campo_chasis].get('type') if campo_chasis else '',
                'relacion': (campos_linea[campo_chasis].get('relation') or '')
                if campo_chasis else '',
                'campo_configurado': configurado,
                'campo_configurado_existe': configurado in campos_linea,
                'candidatos': self._incomel_candidatos_chasis(campos_linea),
            })
        cache_almacenes = {}
        campo_uom = 'product_uom_id' if 'product_uom_id' in campos_linea else 'product_uom'
        lineas = []
        faltantes = []
        for linea in self.line_ids.sorted(lambda l: (l.sequence, l.id)):
            producto = linea.product_id
            dominios = []
            if producto.default_code:
                dominios.append([('default_code', '=', producto.default_code)])
            dominios.append([('name', '=', producto.name)])
            producto_remoto = self._buscar_uno(remoto, 'product.product', dominios, 'producto')
            if not producto_remoto:
                faltantes.append(producto.display_name)
                continue
            vals = {
                'product_id': producto_remoto,
                'name': linea.name,
                'product_uom_qty': linea.product_uom_qty,
                'price_unit': linea.price_unit,
                'discount': linea.discount,
            }
            if linea.product_uom_id:
                uom_remota = self._buscar_uno(
                    remoto, 'uom.uom', [[('name', '=', linea.product_uom_id.name)]],
                    'unidad de medida')
                if uom_remota:
                    vals[campo_uom] = uom_remota
            chasis = (linea.chasis or '').strip()
            d_chasis = {'producto': producto.display_name, 'chasis': chasis,
                        'posicion': len(lineas), 'enviado': ''}
            if chasis and diag is not None:
                diag['lineas'].append(d_chasis)
                if not campo_chasis:
                    diag['sin_campo'] = True
            if chasis:
                if campo_chasis and campos_linea[campo_chasis].get('type') == 'many2one':
                    # En Incomel x_studio_chasis es many2one a stock.lot: se busca el lote/serie
                    # por nombre y producto (cada chasis por separado, se usa el primero).
                    rel = campos_linea[campo_chasis].get('relation') or 'stock.lot'
                    nombre = chasis.split(',')[0].strip()
                    lote = self._incomel_buscar_lote(remoto, rel, nombre, producto_remoto)
                    if lote:
                        vals[campo_chasis] = lote
                        d_chasis['enviado'] = 'lote de Incomel id %s' % lote
                    else:
                        d_chasis['enviado'] = 'no se encontró el lote'
                        if 'Chasis %s' % nombre not in avisos:
                            avisos.append('Chasis %s' % nombre)
                elif campo_chasis:
                    vals[campo_chasis] = chasis
                    d_chasis['enviado'] = 'texto «%s»' % chasis
                elif 'Chasis' not in avisos:
                    avisos.append('Chasis')
            alm_linea = linea.warehouse_id or almacen
            if alm_linea:
                if not campo_alm:
                    if 'Almacén de la línea' not in avisos:
                        avisos.append('Almacén de la línea')
                elif campos_linea[campo_alm].get('type') == 'many2one':
                    if alm_linea.id not in cache_almacenes:
                        doms = []
                        if alm_linea.code:
                            doms.append([('code', '=', alm_linea.code)])
                        doms.append([('name', '=', alm_linea.name)])
                        rel = campos_linea[campo_alm].get('relation') or 'stock.warehouse'
                        if rel != 'stock.warehouse':
                            doms = [[('name', '=', alm_linea.name)]]
                        cache_almacenes[alm_linea.id] = self._buscar_uno(
                            remoto, rel, doms, 'almacén')
                    if cache_almacenes[alm_linea.id]:
                        vals[campo_alm] = cache_almacenes[alm_linea.id]
                    else:
                        raise UserError(
                            'No se encontró el almacén «%s» de la línea en Incomel. '
                            'No se creó ninguna orden.' % alm_linea.display_name)
                else:
                    vals[campo_alm] = alm_linea.name
            lineas.append((0, 0, vals))
        if faltantes:
            raise UserError(
                'No se encontraron estos productos en Incomel (se busca por referencia interna '
                'y luego por nombre exacto): %s. No se creó ninguna orden.'
                % ', '.join(faltantes))
        orden = {
            'partner_id': partner_remoto,
            'pricelist_id': lista_remota,
            'origin': self.name,
            'order_line': lineas,
        }
        if almacen_remoto:
            orden['warehouse_id'] = almacen_remoto
        return orden

    def _incomel_nota_almacenes(self):
        """Nota interna (HTML escapado): almacén de la orden y de cada línea enviada."""
        self.ensure_one()
        lineas = self.line_ids.sorted(lambda l: (l.sequence, l.id))
        if not lineas.filtered('warehouse_id'):
            return ''
        orden = self._incomel_almacen_orden()
        items = []
        for linea in lineas:
            texto = linea.product_id.display_name or ''
            if linea.chasis:
                texto += ' (chasis %s)' % linea.chasis.strip()
            items.append('<li>%s: %s</li>' % (
                _e(texto), _e(linea.warehouse_id.display_name or 'sin almacén')))
        mixto = len(set(lineas.mapped('warehouse_id').ids)) > 1
        return ('<p>Almacenes de la orden enviada a Incomel (%s):</p>'
                '<p>Almacén general de la orden: %s.</p><ul>%s</ul>' % (
                    'una sola orden con líneas de varios almacenes' if mixto
                    else 'todas las líneas del mismo almacén',
                    _e(orden.display_name or 'ninguno'), ''.join(items)))

    def _incomel_marcar_fallido(self, mensaje):
        """Deja la venta en Fallido con el mensaje visible. Se confirma en la base (no se
        relanza el error, para que el cambio no se pierda)."""
        self.with_context(incomel_forzar=True).write(
            {'estado_venta': 'fallido', 'error_envio': mensaje})
        self.message_post(body='El envío a Incomel falló: %s' % mensaje)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Confirmar venta',
                'message': 'El envío a Incomel falló: %s' % mensaje,
                'type': 'danger',
                'sticky': True,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_confirmar_venta_incomel(self):
        self.ensure_one()
        if self.remote_order_id or self.estado_venta == 'confirmado':
            raise UserError('Esta oportunidad ya generó la orden %s en Incomel.'
                            % (self.remote_order_name or self.remote_order_id))
        conexion = self._conexion_incomel()
        try:
            remoto = conexion._cliente_remoto()
            avisos = []
            diag = {}
            valores = self._preparar_orden_remota(remoto, avisos, diag)
            extra, faltantes = self._incomel_datos_extra_orden(remoto)
            faltantes = list(faltantes) + list(avisos)
            valores.update(extra)
            orden_id = remoto.execute('sale.order', 'create', valores)
            nombre = remoto.execute('sale.order', 'read', [orden_id], fields=['name'])
            self._incomel_verificar_chasis(remoto, orden_id, valores, avisos, diag)
            faltantes = list(faltantes) + [a for a in avisos if a not in faltantes]
        except UserError as exc:
            return self._incomel_marcar_fallido(exc.args[0] if exc.args else str(exc))
        except Exception as exc:  # noqa: BLE001 - red, protocolo, credenciales
            _logger.info('CRM Incomel: oportunidad %s, error remoto: %s',
                         self.id, type(exc).__name__)
            return self._incomel_marcar_fallido(
                'No se pudo crear la orden en Incomel: %s' % mensaje_error(exc))
        nombre = nombre[0]['name'] if nombre else str(orden_id)
        self.with_context(incomel_forzar=True).write({
            'remote_order_id': orden_id, 'remote_order_name': nombre,
            'estado_venta': 'confirmado', 'error_envio': False})
        aviso = ''
        if faltantes:
            aviso = (' Estos datos no se enviaron o no quedaron guardados en Incomel: %s.'
                     % ', '.join(faltantes))
        self.message_post(body='Orden de venta %s creada en Incomel (id %s).%s'
                          % (nombre, orden_id, aviso))
        try:
            nota_alm = self._incomel_nota_almacenes()
            if nota_alm:
                self.message_post(body=Markup(nota_alm), message_type='comment',
                                  subtype_xmlid='mail.mt_note')
        except Exception as exc:  # noqa: BLE001 - la nota nunca bloquea
            _logger.info('CRM Incomel: oportunidad %s, nota de almacenes: %s',
                         self.id, type(exc).__name__)
        try:
            nota = self._incomel_nota_chasis(diag)
            if nota:
                self.message_post(body=Markup(nota), message_type='comment',
                                  subtype_xmlid='mail.mt_note')
        except Exception as exc:  # noqa: BLE001 - el diagnóstico nunca bloquea
            _logger.info('CRM Incomel: oportunidad %s, nota de chasis: %s',
                         self.id, type(exc).__name__)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Confirmar venta',
                'message': 'Se creó la orden de venta %s en Incomel.' % nombre,
                'type': 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }
