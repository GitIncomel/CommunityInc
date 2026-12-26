from odoo import api, fields, models
from odoo.exceptions import UserError


class DisponibilidadWizard(models.TransientModel):
    _name = 'crm.lead.disponibilidad.wizard'
    _description = 'Consulta de disponibilidad de producto'

    lead_id = fields.Many2one('crm.lead', string='Oportunidad', required=True, readonly=True,
                              ondelete='cascade')
    pricelist_id = fields.Many2one(related='lead_id.pricelist_id', string='Lista de precios',
                                   readonly=True)
    almacen_id = fields.Many2one(
        'stock.warehouse', string='Almacén', compute='_compute_almacen_id', store=True,
        readonly=False,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help='Se toma de la oportunidad si está definido. Si se elige uno, solo se muestran '
             'las existencias de ese almacén.')
    almacen_bloqueado = fields.Boolean(
        compute='_compute_almacen_bloqueado',
        help='Verdadero si la oportunidad ya tiene un almacén fijo: no se puede elegir otro.')
    company_id = fields.Many2one(related='lead_id.company_id')
    modo = fields.Selection(
        [('existente', 'Producto existente'), ('consulta', 'Consulta de producto')],
        string='Tipo de producto', default='consulta', required=True)
    codigo_consulta = fields.Char(
        string='Código de barras a consultar',
        help='Se busca en Incomel; si el producto no existe aquí, se crea con su información.')
    aviso = fields.Text(string='Aviso', readonly=True)
    product_id = fields.Many2one('product.product', string='Producto',
                                 domain="[('sale_ok', '=', True)]")
    barcode = fields.Char(string='Cod. Barras', related='product_id.barcode', readonly=True)
    quantity = fields.Float(string='Cantidad', default=1.0, digits='Product Unit')
    price = fields.Float(string='Precio unitario', readonly=True, digits='Product Price')
    consultado = fields.Boolean(readonly=True)
    resultado_ids = fields.One2many('crm.lead.disponibilidad.wizard.line', 'wizard_id',
                                    string='Disponibilidad')
    disponible_almacen = fields.Float(
        string='Disponible en el almacén', digits='Product Unit', readonly=True,
        compute='_compute_disponible_almacen',
        help='Existencias del producto dentro del almacén elegido (según la consulta a Incomel).')
    resultado_elegido_id = fields.Many2one(
        'crm.lead.disponibilidad.wizard.line', string='Almacén elegido',
        domain="[('wizard_id', '=', id)]")

    @api.depends('lead_id', 'lead_id.almacen_id')
    def _compute_almacen_id(self):
        for wiz in self:
            if wiz.lead_id.almacen_id:
                # Almacén fijo de la oportunidad (ya tiene líneas o se definió antes).
                wiz.almacen_id = wiz.lead_id.almacen_id
            elif not wiz.almacen_id:
                wiz.almacen_id = wiz.lead_id.almacen_id

    @api.depends('lead_id.almacen_id')
    def _compute_almacen_bloqueado(self):
        for wiz in self:
            wiz.almacen_bloqueado = bool(wiz.lead_id.almacen_id)

    def _validar_almacen_oportunidad(self):
        fijo = self.lead_id.almacen_id
        if fijo and self.almacen_id != fijo:
            raise UserError(
                'La oportunidad tiene el almacén fijo en «%s»; no se puede usar otro almacén.'
                % fijo.display_name)

    @api.depends('consultado', 'almacen_id', 'resultado_ids.disponible',
                 'resultado_ids.warehouse_id')
    def _compute_disponible_almacen(self):
        for wiz in self:
            filas = wiz.resultado_ids.filtered(lambda r: r.warehouse_id == wiz.almacen_id)
            wiz.disponible_almacen = sum(filas.mapped('disponible')) if wiz.almacen_id else 0.0

    def action_quitar_almacen(self):
        """El radio no permite vaciar la selección: este botón vuelve a «todos los almacenes»."""
        self.ensure_one()
        if self.lead_id.almacen_id:
            raise UserError('El almacén de la oportunidad está fijo; no se puede quitar.')
        self.almacen_id = False
        self._onchange_limpiar_resultado()
        return self._reabrir()

    @api.onchange('product_id', 'quantity', 'almacen_id', 'modo', 'codigo_consulta')
    def _onchange_limpiar_resultado(self):
        self.consultado = False
        self.aviso = False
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

    def action_buscar_producto(self):
        """«Consulta de producto»: trae (o reutiliza) el producto por código de barras y sigue
        igual que con un producto existente: consulta la disponibilidad."""
        self.ensure_one()
        self._validar_almacen_oportunidad()
        faltan = []
        if not self.almacen_id:
            faltan.append('Almacén')
        if not (self.codigo_consulta or '').strip():
            faltan.append('Código de barras a consultar')
        if faltan:
            raise UserError('Faltan campos por llenar: %s. Complételos y vuelva a presionar '
                            '«Buscar producto y consultar disponibilidad».' % ', '.join(faltan))
        conexion = self.lead_id._conexion_incomel()  # errores claros: sin conexión / desactivada
        producto, avisos = self.env['conexion.incomel.importador'].importar_producto(
            conexion, self.codigo_consulta)
        nota = ('Producto «%s» listo. ' % producto.display_name)
        if avisos:
            nota += 'Campos sin relacionar: %s.' % '; '.join(avisos)
        # El tipo sigue en «consulta»; el producto queda guardado y se consulta su disponibilidad.
        self.write({'product_id': producto.id, 'consultado': False, 'aviso': nota})
        try:
            with self.env.cr.savepoint():
                return self.action_consultar_disponibilidad()
        except UserError as exc:
            self.aviso = '%s%s' % (nota, exc.args[0] if exc.args else exc)
            return self._reabrir()

    def action_consultar_disponibilidad(self):
        self.ensure_one()
        self._validar_almacen_oportunidad()
        if not self.product_id:
            raise UserError('Seleccione el producto.')
        if not self.product_id.barcode:
            raise UserError('El producto «%s» no tiene código de barras; es necesario para consultar la disponibilidad.'
                            % self.product_id.display_name)
        if self.quantity <= 0:
            raise UserError('La cantidad debe ser mayor que cero.')
        resp = self.lead_id._incomel_get_precio_ubicaciones(
            self.pricelist_id, self.product_id.barcode, self.quantity,
            self.almacen_id.code or None)
        ubicaciones = (resp or {}).get('ubicaciones') or []
        if not ubicaciones:
            raise UserError('Incomel no reportó almacenes con el producto «%s».' % self.product_id.display_name)
        filas = [(u, self._buscar_almacen(u.get('almacen_codigo'), u.get('almacen_nombre')))
                 for u in ubicaciones]
        if self.almacen_id:
            # Filtro del lado de Odoo: la API puede devolver todos los almacenes.
            filas = [(u, wh) for u, wh in filas if wh == self.almacen_id]
            if not filas:
                raise UserError(
                    'Incomel no reportó existencias del producto «%s» en el almacén «%s».'
                    % (self.product_id.display_name, self.almacen_id.display_name))
        self.resultado_ids.unlink()
        self.env['crm.lead.disponibilidad.wizard.line'].create([{
            'wizard_id': self.id,
            'almacen_codigo': u.get('almacen_codigo') or '',
            'almacen_nombre': u.get('almacen_nombre') or '',
            'disponible': u.get('disponible') or 0.0,
            'precio': u.get('precio') if u.get('precio') is not None else (resp.get('price') or 0.0),
            'chasis': u.get('chasis') or '',
            'warehouse_id': wh.id,
        } for u, wh in filas])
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
        self._validar_almacen_oportunidad()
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
            'chasis': elegido.chasis or False,
        })
        return {'type': 'ir.actions.act_window_close'}


class DisponibilidadWizardLine(models.TransientModel):
    _name = 'crm.lead.disponibilidad.wizard.line'
    _description = 'Disponibilidad por almacén (resultado de la consulta)'

    wizard_id = fields.Many2one('crm.lead.disponibilidad.wizard', required=True, ondelete='cascade')
    almacen_codigo = fields.Char(string='Código')
    almacen_nombre = fields.Char(string='Almacén en Incomel')
    chasis = fields.Char(string='Chasis')
    disponible = fields.Float(string='Disponible', digits='Product Unit')
    precio = fields.Float(string='Precio', digits='Product Price')
    warehouse_id = fields.Many2one('stock.warehouse', string='Almacén local')

    @api.depends('almacen_codigo', 'almacen_nombre', 'disponible')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s (%s) — disponible: %s' % (
                rec.almacen_nombre or rec.almacen_codigo, rec.almacen_codigo or '-', rec.disponible)
