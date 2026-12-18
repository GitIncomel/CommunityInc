import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.conexion_incomel.models.xmlrpc_client import mensaje_error

_logger = logging.getLogger(__name__)

PARAM_ACTIVA = 'crm_incomel.activar_conexion'
PARAM_CONEXION = 'crm_incomel.conexion_id'


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    pricelist_id = fields.Many2one(
        'product.pricelist', string='Lista de precios', check_company=True,
        compute='_compute_pricelist_id', store=True, readonly=False, tracking=True,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    currency_id = fields.Many2one(
        'res.currency', string='Moneda', related='pricelist_id.currency_id',
        store=True, readonly=True)
    line_ids = fields.One2many('crm.lead.line', 'lead_id', string='Líneas de la venta', copy=True)
    amount_untaxed_lines = fields.Monetary(
        string='Base imponible', compute='_compute_amount_lines', currency_field='currency_id')
    amount_total_lines = fields.Monetary(
        string='Total', compute='_compute_amount_lines', currency_field='currency_id')
    conexion_incomel_activa = fields.Boolean(compute='_compute_conexion_incomel_activa')
    remote_order_id = fields.Integer(string='ID de la orden en Incomel', readonly=True, copy=False)
    remote_order_name = fields.Char(string='Orden de venta en Incomel', readonly=True, copy=False)

    @api.depends('partner_id', 'company_id')
    def _compute_pricelist_id(self):
        for lead in self:
            if lead.partner_id:
                partner = lead.partner_id.with_company(lead.company_id or self.env.company)
                lead.pricelist_id = partner.property_product_pricelist
            elif not lead.pricelist_id:
                lead.pricelist_id = False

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

    def _preparar_orden_remota(self, remoto):
        """Resuelve cliente, lista de precios y productos en el remoto. No crea nada."""
        self.ensure_one()
        if not self.partner_id:
            raise UserError('Seleccione el cliente de la oportunidad antes de confirmar la venta.')
        if not self.pricelist_id:
            raise UserError('Seleccione la lista de precios de la oportunidad.')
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
        campos_linea = remoto.execute('sale.order.line', 'fields_get', attributes=['type'])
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
            lineas.append((0, 0, vals))
        if faltantes:
            raise UserError(
                'No se encontraron estos productos en Incomel (se busca por referencia interna '
                'y luego por nombre exacto): %s. No se creó ninguna orden.'
                % ', '.join(faltantes))
        return {
            'partner_id': partner_remoto,
            'pricelist_id': lista_remota,
            'origin': self.name,
            'order_line': lineas,
        }

    def action_confirmar_venta_incomel(self):
        self.ensure_one()
        if self.remote_order_id:
            raise UserError('Esta oportunidad ya generó la orden %s en Incomel.'
                            % (self.remote_order_name or self.remote_order_id))
        conexion = self._conexion_incomel()
        remoto = conexion._cliente_remoto()
        try:
            valores = self._preparar_orden_remota(remoto)
            orden_id = remoto.execute('sale.order', 'create', valores)
            nombre = remoto.execute('sale.order', 'read', [orden_id], fields=['name'])
        except UserError:
            raise
        except Exception as exc:  # noqa: BLE001 - red, protocolo, credenciales
            _logger.info('CRM Incomel: oportunidad %s, error remoto: %s',
                         self.id, type(exc).__name__)
            raise UserError('No se pudo crear la orden en Incomel: %s' % mensaje_error(exc))
        nombre = nombre[0]['name'] if nombre else str(orden_id)
        self.write({'remote_order_id': orden_id, 'remote_order_name': nombre})
        self.message_post(body='Orden de venta %s creada en Incomel (id %s).' % (nombre, orden_id))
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
