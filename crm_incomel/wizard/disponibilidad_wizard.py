from odoo import api, fields, models
from odoo.exceptions import UserError


class DisponibilidadWizard(models.TransientModel):
    _name = 'crm.lead.disponibilidad.wizard'
    _description = 'Consulta de disponibilidad de producto'

    lead_id = fields.Many2one('crm.lead', string='Oportunidad', required=True, readonly=True,
                              ondelete='cascade')
    pricelist_id = fields.Many2one(related='lead_id.pricelist_id', string='Lista de precios',
                                   readonly=True)
    product_id = fields.Many2one('product.product', string='Producto', required=True,
                                 domain="[('sale_ok', '=', True)]")
    barcode = fields.Char(string='Cod. Barras', related='product_id.barcode', readonly=True)
    quantity = fields.Float(string='Cantidad', default=1.0, digits='Product Unit')
    price = fields.Float(string='Precio unitario', readonly=True, digits='Product Price')
    consultado = fields.Boolean(readonly=True)
    resultado_ids = fields.One2many('crm.lead.disponibilidad.wizard.line', 'wizard_id',
                                    string='Disponibilidad')
    resultado_elegido_id = fields.Many2one(
        'crm.lead.disponibilidad.wizard.line', string='Almacén elegido',
        domain="[('wizard_id', '=', id)]")

    @api.onchange('product_id', 'quantity')
    def _onchange_limpiar_resultado(self):
        self.consultado = False
        self.price = 0.0
        self.resultado_elegido_id = False
        self.resultado_ids = [(5, 0, 0)]

    def _buscar_almacen(self, codigo, nombre):
        domain_company = [('company_id', 'in', [False, self.lead_id.company_id.id or self.env.company.id])]
        Warehouse = self.env['stock.warehouse']
        if codigo:
            wh = Warehouse.search(domain_company + [('code', '=', codigo)], limit=1)
            if wh:
                return wh
        if nombre:
            return Warehouse.search(domain_company + [('name', '=', nombre)], limit=1)
        return Warehouse

    def action_consultar_disponibilidad(self):
        self.ensure_one()
        if not self.product_id.barcode:
            raise UserError('El producto «%s» no tiene código de barras; es necesario para consultar la disponibilidad.'
                            % self.product_id.display_name)
        if self.quantity <= 0:
            raise UserError('La cantidad debe ser mayor que cero.')
        resp = self.lead_id._incomel_get_precio_ubicaciones(
            self.pricelist_id, self.product_id.barcode, self.quantity)
        ubicaciones = (resp or {}).get('ubicaciones') or []
        if not ubicaciones:
            raise UserError('Incomel no reportó almacenes con el producto «%s».' % self.product_id.display_name)
        self.resultado_ids.unlink()
        self.env['crm.lead.disponibilidad.wizard.line'].create([{
            'wizard_id': self.id,
            'almacen_codigo': u.get('almacen_codigo') or '',
            'almacen_nombre': u.get('almacen_nombre') or '',
            'disponible': u.get('disponible') or 0.0,
            'precio': u.get('precio') if u.get('precio') is not None else (resp.get('price') or 0.0),
            'warehouse_id': self._buscar_almacen(
                u.get('almacen_codigo'), u.get('almacen_nombre')).id,
        } for u in ubicaciones])
        self.write({'price': resp.get('price') or 0.0, 'consultado': True,
                    'resultado_elegido_id': False})
        return self._reabrir()

    def _reabrir(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_agregar_linea(self):
        self.ensure_one()
        elegido = self.resultado_elegido_id
        if not self.consultado or not elegido:
            raise UserError('Consulte la disponibilidad y elija el almacén de donde tomar el producto.')
        if not elegido.warehouse_id:
            raise UserError(
                'No existe en este sistema un almacén que corresponda a «%s» (%s). '
                'Cree o corrija el almacén (mismo código o mismo nombre que en Incomel).'
                % (elegido.almacen_nombre or '-', elegido.almacen_codigo or '-'))
        self.env['crm.lead.line'].create({
            'lead_id': self.lead_id.id,
            'product_id': self.product_id.id,
            'product_uom_qty': self.quantity,
            'price_unit': elegido.precio if elegido.precio else self.price,
            'disponible': elegido.disponible,
            'warehouse_id': elegido.warehouse_id.id,
        })
        return {'type': 'ir.actions.act_window_close'}


class DisponibilidadWizardLine(models.TransientModel):
    _name = 'crm.lead.disponibilidad.wizard.line'
    _description = 'Disponibilidad por almacén (resultado de la consulta)'

    wizard_id = fields.Many2one('crm.lead.disponibilidad.wizard', required=True, ondelete='cascade')
    almacen_codigo = fields.Char(string='Código')
    almacen_nombre = fields.Char(string='Almacén en Incomel')
    disponible = fields.Float(string='Disponible', digits='Product Unit')
    precio = fields.Float(string='Precio', digits='Product Price')
    warehouse_id = fields.Many2one('stock.warehouse', string='Almacén local')

    @api.depends('almacen_codigo', 'almacen_nombre', 'disponible')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s (%s) — disponible: %s' % (
                rec.almacen_nombre or rec.almacen_codigo, rec.almacen_codigo or '-', rec.disponible)
