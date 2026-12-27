from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class CrmLeadLine(models.Model):
    _name = 'crm.lead.line'
    _description = 'Línea de venta de la oportunidad'
    _order = 'lead_id, sequence, id'

    lead_id = fields.Many2one('crm.lead', string='Oportunidad', required=True,
                              ondelete='cascade', index=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    company_id = fields.Many2one(related='lead_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(
        'res.currency', string='Moneda', compute='_compute_currency_id', store=True)
    product_id = fields.Many2one(
        'product.product', string='Producto', required=True, check_company=True,
        domain="[('sale_ok', '=', True)]", change_default=True, index='btree_not_null')
    name = fields.Text(string='Descripción', compute='_compute_name', store=True,
                       readonly=False, required=True, precompute=True)
    product_uom_qty = fields.Float(string='Cantidad', default=1.0, required=True,
                                   digits='Product Unit')
    product_uom_id = fields.Many2one(
        'uom.uom', string='Unidad de medida', compute='_compute_product_uom_id',
        store=True, readonly=False, precompute=True)
    price_unit = fields.Float(
        string='Precio unitario', compute='_compute_price_unit', store=True,
        readonly=False, precompute=True, digits='Product Price')
    discount = fields.Float(string='Descuento (%)', default=0.0, digits='Discount')
    tax_ids = fields.Many2many(
        'account.tax', string='Impuestos', compute='_compute_tax_ids', store=True,
        readonly=False, precompute=True, check_company=True,
        context={'active_test': False},
        domain="[('type_tax_use', '=', 'sale')]")
    price_subtotal = fields.Monetary(
        string='Subtotal', compute='_compute_amount', store=True)
    price_total = fields.Monetary(
        string='Total con impuestos', compute='_compute_amount', store=True)

    barcode = fields.Char(string='Cod. Barras', related='product_id.barcode', readonly=True)
    chasis = fields.Char(string='Chasis', readonly=True, copy=True)
    disponible = fields.Float(string='Disponible', readonly=True, digits='Product Unit')
    warehouse_id = fields.Many2one('stock.warehouse', string='Almacén', check_company=True)

    @api.depends('lead_id.currency_id', 'lead_id.company_id.currency_id')
    def _compute_currency_id(self):
        for line in self:
            line.currency_id = (line.lead_id.currency_id
                                or line.lead_id.company_id.currency_id
                                or self.env.company.currency_id)

    @api.depends('product_id')
    def _compute_name(self):
        for line in self:
            if line.product_id:
                line.name = line.product_id.get_product_multiline_description_sale()

    @api.depends('product_id')
    def _compute_product_uom_id(self):
        for line in self:
            if line.product_id and (
                    not line.product_uom_id
                    or line.product_id.uom_id.id != line.product_uom_id.id):
                line.product_uom_id = line.product_id.uom_id

    @api.depends('product_id', 'product_uom_id', 'product_uom_qty',
                 'lead_id.pricelist_id', 'lead_id.currency_id')
    def _compute_price_unit(self):
        for line in self:
            if not line.product_id:
                line.price_unit = 0.0
                continue
            pricelist = line.lead_id.pricelist_id
            if pricelist:
                line.price_unit = pricelist._get_product_price(
                    line.product_id,
                    quantity=line.product_uom_qty or 1.0,
                    uom=line.product_uom_id,
                    date=fields.Date.context_today(line),
                    currency=line.currency_id,
                )
            else:
                line.price_unit = line.product_id.lst_price

    @api.depends('product_id', 'company_id')
    def _compute_tax_ids(self):
        for line in self:
            company = line.company_id or self.env.company
            taxes = line.product_id.taxes_id.filtered(
                lambda t: t.company_id == company) if line.product_id else self.env['account.tax']
            line.tax_ids = taxes

    @api.depends('product_uom_qty', 'discount', 'price_unit', 'tax_ids', 'currency_id',
                 'product_id', 'lead_id.partner_id')
    def _compute_amount(self):
        for line in self:
            price = line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            currency = line.currency_id or self.env.company.currency_id
            if line.tax_ids:
                res = line.tax_ids.compute_all(
                    price, currency, line.product_uom_qty, product=line.product_id,
                    partner=line.lead_id.partner_id)
                line.price_subtotal = res['total_excluded']
                line.price_total = res['total_included']
            else:
                subtotal = currency.round(price * line.product_uom_qty)
                line.price_subtotal = subtotal
                line.price_total = subtotal

    @staticmethod
    def _incomel_clave_chasis(chasis):
        return ''.join((chasis or '').split()).upper()

    @api.constrains('chasis', 'product_uom_qty', 'lead_id')
    def _check_chasis(self):
        for linea in self:
            clave = self._incomel_clave_chasis(linea.chasis)
            if not clave:
                continue
            if linea.product_uom_qty != 1:
                raise ValidationError(
                    'Los productos con chasis se agregan de uno en uno: cantidad 1 por línea.')
            otras = self.search([('lead_id', '=', linea.lead_id.id), ('id', '!=', linea.id),
                                 ('chasis', '!=', False)])
            if any(self._incomel_clave_chasis(o.chasis) == clave for o in otras):
                raise ValidationError(
                    'El chasis «%s» ya está en otra línea de esta oportunidad. '
                    'No se puede repetir el mismo chasis.' % linea.chasis.strip())

    def _incomel_bloqueada(self):
        return not self.env.context.get('incomel_forzar') and any(
            l.lead_id.estado_venta == 'confirmado' for l in self)

    def _incomel_validar_almacen(self, lead, almacen_id):
        """El almacén de la línea es el de la oportunidad (como la lista de precios)."""
        if lead.almacen_id and almacen_id and almacen_id != lead.almacen_id.id:
            raise UserError(
                'La oportunidad %s tiene el almacén fijo en «%s»: no se pueden agregar ni '
                'mover productos a otro almacén.' % (lead.display_name, lead.almacen_id.display_name))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('incomel_forzar'):
            leads = self.env['crm.lead'].browse(
                [v['lead_id'] for v in vals_list if v.get('lead_id')])
            if any(l.estado_venta == 'confirmado' for l in leads):
                raise UserError('La venta ya está Confirmada en Incomel: las líneas enviadas '
                                'no se pueden modificar.')
        Lead = self.env['crm.lead']
        for vals in vals_list:
            lead = Lead.browse(vals.get('lead_id'))
            if not lead:
                continue
            if lead.almacen_id:
                self._incomel_validar_almacen(lead, vals.get('warehouse_id'))
                vals['warehouse_id'] = lead.almacen_id.id
            elif vals.get('warehouse_id'):
                # Primera línea con almacén: queda fijo en toda la oportunidad.
                lead.with_context(incomel_forzar=True).write({'almacen_id': vals['warehouse_id']})
        return super().create(vals_list)

    def write(self, vals):
        if self._incomel_bloqueada():
            raise UserError('La venta ya está Confirmada en Incomel: las líneas enviadas '
                            'no se pueden modificar.')
        if 'warehouse_id' in vals and not self.env.context.get('incomel_forzar'):
            for linea in self:
                if linea.lead_id.almacen_id:
                    self._incomel_validar_almacen(linea.lead_id, vals['warehouse_id'] or False)
                    if not vals['warehouse_id']:
                        vals = dict(vals, warehouse_id=linea.lead_id.almacen_id.id)
        return super().write(vals)

    def unlink(self):
        if self._incomel_bloqueada():
            raise UserError('La venta ya está Confirmada en Incomel: las líneas enviadas '
                            'no se pueden eliminar.')
        return super().unlink()
