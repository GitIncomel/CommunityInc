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
        related='lead_id.almacen_id', string='Almacén', readonly=True,
        help='Almacén de referencia de la oportunidad. No limita la consulta: se muestran '
             'todas las ubicaciones y la de referencia aparece primero si está disponible.')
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
    pricelist_consultada_id = fields.Many2one('product.pricelist', readonly=True)
    cantidad_consultada = fields.Float(readonly=True, digits='Product Unit')
    resultado_ids = fields.One2many('crm.lead.disponibilidad.wizard.line', 'wizard_id',
                                    string='Disponibilidad')
    disponible_almacen = fields.Float(
        string='Disponible en el almacén', digits='Product Unit', readonly=True,
        compute='_compute_disponible_almacen',
        help='Existencias del producto en el almacén de referencia de la oportunidad.')
    resultado_elegido_id = fields.Many2one(
        'crm.lead.disponibilidad.wizard.line', string='Almacén elegido',
        domain="[('wizard_id', '=', id)]")
    chasis_opciones = fields.Integer(compute='_compute_chasis_opciones')
    chasis_libres_ids = fields.Many2many(
        'crm.lead.disponibilidad.wizard.chasis', compute='_compute_chasis_libres',
        help='Chasis del almacén elegido que aún no están en una línea de la oportunidad.')
    chasis_elegido_id = fields.Many2one(
        'crm.lead.disponibilidad.wizard.chasis', string='Chasis',
        domain="[('id', 'in', chasis_libres_ids)]",
        help='Chasis correspondiente a la fila seleccionada.')

    def _chasis_libres(self):
        """Chasis del almacén elegido que no están ya en una línea de esta oportunidad."""
        self.ensure_one()
        Linea = self.env['crm.lead.line']
        usados = {Linea._incomel_clave_chasis(c)
                  for c in self.lead_id.line_ids.mapped('chasis') if c}
        return self.resultado_elegido_id.chasis_ids.filtered(
            lambda c: Linea._incomel_clave_chasis(c.name) not in usados)

    @api.depends('resultado_elegido_id.chasis_ids', 'lead_id.line_ids.chasis')
    def _compute_chasis_libres(self):
        for wiz in self:
            wiz.chasis_libres_ids = wiz._chasis_libres()

    @api.depends('resultado_elegido_id.chasis_ids', 'lead_id.line_ids.chasis')
    def _compute_chasis_opciones(self):
        for wiz in self:
            wiz.chasis_opciones = len(wiz._chasis_libres())

    @api.onchange('resultado_elegido_id')
    def _onchange_resultado_elegido_id(self):
        """La fila identifica tanto el almacén como el chasis, si lo tiene."""
        libres = self._chasis_libres()
        self.chasis_elegido_id = libres if len(libres) == 1 else False
        if self.resultado_elegido_id:
            self.price = self.resultado_elegido_id.precio
            if self.resultado_elegido_id.chasis_ids:
                self.quantity = 1.0
            else:
                return self._onchange_quantity()

    @api.onchange('quantity')
    def _onchange_quantity(self):
        if not self.resultado_elegido_id:
            return
        limite = self.resultado_elegido_id.disponible
        if self.resultado_elegido_id.chasis_ids:
            self.quantity = 1.0
        elif self.quantity > limite:
            self.quantity = limite
            return {'warning': {
                'title': 'Cantidad no disponible',
                'message': 'La cantidad no puede superar las existencias de la ubicación seleccionada (%s).' % limite,
            }}

    @api.model_create_multi
    def create(self, vals_list):
        if any('almacen_id' in vals for vals in vals_list):
            raise UserError('El almacén de referencia se define en la oportunidad.')
        return super().create(vals_list)

    def write(self, vals):
        if 'almacen_id' in vals:
            raise UserError('El almacén de referencia se define en la oportunidad.')
        return super().write(vals)

    @api.depends('consultado', 'almacen_id', 'resultado_ids.disponible',
                 'resultado_ids.warehouse_id')
    def _compute_disponible_almacen(self):
        for wiz in self:
            filas = wiz.resultado_ids.filtered(lambda r: r.warehouse_id == wiz.almacen_id)
            wiz.disponible_almacen = sum(filas.mapped('disponible')) if wiz.almacen_id else 0.0

    @api.onchange('product_id', 'almacen_id', 'modo', 'codigo_consulta')
    def _onchange_limpiar_resultado(self):
        self.consultado = False
        self.chasis_elegido_id = False
        self.aviso = False
        self.price = 0.0
        self.cantidad_consultada = 0.0
        self.pricelist_consultada_id = False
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
        self.lead_id._incomel_validar_lista(self.pricelist_id, requerida=True)
        faltan = []
        if not self.almacen_id:
            faltan.append('Almacén')
        if not (self.codigo_consulta or '').strip():
            faltan.append('Código de barras a consultar')
        if faltan:
            raise UserError('Faltan campos por llenar: %s. Complételos y vuelva a presionar '
                            '«Buscar producto y consultar disponibilidad».' % ', '.join(faltan))
        conexion = self.lead_id._conexion_incomel()  # errores claros: sin conexión / desactivada
        producto, _avisos = self.env['conexion.incomel.importador'].importar_producto(
            conexion, self.codigo_consulta)
        # El tipo sigue en «consulta»; el producto queda guardado y se consulta su disponibilidad.
        self.resultado_ids.unlink()
        self.write({'product_id': producto.id, 'consultado': False, 'aviso': False,
                    'resultado_elegido_id': False, 'chasis_elegido_id': False,
                    'cantidad_consultada': 0.0, 'pricelist_consultada_id': False, 'price': 0.0})
        try:
            with self.env.cr.savepoint():
                return self.action_consultar_disponibilidad()
        except UserError as exc:
            self.aviso = exc.args[0] if exc.args else str(exc)
            return self._reabrir()

    def action_consultar_disponibilidad(self):
        self.ensure_one()
        self.lead_id._incomel_validar_lista(self.pricelist_id, requerida=True)
        if not self.product_id:
            raise UserError('Seleccione el producto.')
        if not self.product_id.barcode:
            raise UserError('El producto «%s» no tiene código de barras; es necesario para consultar la disponibilidad.'
                            % self.product_id.display_name)
        if self.quantity <= 0:
            raise UserError('La cantidad debe ser mayor que cero.')
        resp = self.lead_id._incomel_get_precio_ubicaciones(
            self.pricelist_id, self.product_id.barcode, self.quantity,
            self.almacen_id.code or None)   # referencia para la API; no limita las ubicaciones
        resp = resp or {}
        self.resultado_ids.unlink()
        valores = self._filas_disponibles(resp)
        if valores:
            self.env['crm.lead.disponibilidad.wizard.line'].create(valores)
        self.write({
            'price': resp.get('price') or 0.0,
            'cantidad_consultada': self.quantity,
            'pricelist_consultada_id': self.pricelist_id.id,
            'consultado': bool(valores),
            'resultado_elegido_id': False,
            'chasis_elegido_id': False,
            'aviso': ('Se encontró disponibilidad.' if valores else
                      'No se encontró disponibilidad en ninguna ubicación permitida.'),
        })
        return self._reabrir()

    def _filas_disponibles(self, resp):
        """Una fila por chasis libre; los artículos sin chasis conservan su stock por almacén."""
        self.ensure_one()
        Linea = self.env['crm.lead.line']
        usados = {Linea._incomel_clave_chasis(c) for c in self.lead_id.line_ids.mapped('chasis') if c}
        filas = [(u, self._buscar_almacen(u.get('almacen_codigo'), u.get('almacen_nombre')))
                 for u in (resp.get('ubicaciones') or []) if (u.get('disponible') or 0.0) > 0]
        if self.almacen_id:
            filas.sort(key=lambda f: f[1] != self.almacen_id)
        valores = []
        for u, wh in filas:
            stock = u.get('disponible') or 0.0
            base = {
                'wizard_id': self.id,
                'almacen_codigo': u.get('almacen_codigo') or '',
                'almacen_nombre': u.get('almacen_nombre') or '',
                'precio': u.get('precio') if u.get('precio') is not None else (resp.get('price') or 0.0),
                'warehouse_id': wh.id,
            }
            lista = u.get('chasis_lista') or []
            if not lista:
                valores.append(dict(base, disponible=stock))
                continue
            if stock < 1.0:
                continue
            vistos = set(usados)
            for chasis in lista:
                clave = Linea._incomel_clave_chasis(chasis)
                if not clave or clave in vistos:
                    continue
                vistos.add(clave)
                valores.append(dict(base, disponible=1.0,
                                    chasis_ids=[(0, 0, {'name': chasis})]))
        return valores

    def _reabrir(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Agregar producto',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_agregar_linea(self):
        self.ensure_one()
        elegido = self.resultado_elegido_id
        if not self.consultado or not elegido or elegido.wizard_id != self:
            raise UserError('Consulte la disponibilidad y elija el almacén de donde tomar el producto.')
        self.lead_id._incomel_validar_lista(self.pricelist_id, requerida=True)
        if self.pricelist_consultada_id != self.pricelist_id:
            raise UserError('La lista de precios cambió después de la consulta. Consulte nuevamente la disponibilidad.')
        if not elegido.warehouse_id:
            raise UserError(
                'No existe en este sistema un almacén que corresponda a «%s» (%s). '
                'Cree o corrija el almacén (mismo código o mismo nombre que en Incomel).'
                % (elegido.almacen_nombre or '-', elegido.almacen_codigo or '-'))
        chasis = elegido.chasis_ids
        nombre_chasis = False
        if chasis:
            if self.quantity != 1:
                raise UserError('Los productos con chasis se agregan de uno en uno: '
                                'cantidad 1 por línea.')
            libres = self._chasis_libres()
            if not libres:
                raise UserError('Todos los chasis de esta fila ya están en líneas de esta oportunidad.')
            if len(chasis) != 1 or (self.chasis_elegido_id and self.chasis_elegido_id not in libres):
                raise UserError('Seleccione nuevamente la fila del chasis que desea agregar.')
            nombre_chasis = libres.name
        if not 0 < self.quantity <= elegido.disponible:
            raise UserError('La cantidad debe ser mayor que cero y no puede superar las existencias '
                            'de la ubicación seleccionada (%s).' % elegido.disponible)
        precio, disponible = elegido.precio, elegido.disponible
        # Si el usuario cambió la cantidad tras consultar, se vuelve a pedir el precio y stock
        # para esa cantidad antes de agregar; no se cambia el almacén/chasis elegido.
        if self.quantity != self.cantidad_consultada:
            resp = self.lead_id._incomel_get_precio_ubicaciones(
                self.pricelist_id, self.product_id.barcode, self.quantity, self.almacen_id.code or None)
            clave = self.env['crm.lead.line']._incomel_clave_chasis
            coincidencias = [v for v in self._filas_disponibles(resp or {})
                             if v['warehouse_id'] == elegido.warehouse_id.id
                             and v['almacen_codigo'] == (elegido.almacen_codigo or '')
                             and v['almacen_nombre'] == (elegido.almacen_nombre or '')
                             and clave(v['chasis_ids'][0][2]['name'] if v.get('chasis_ids') else False)
                             == clave(nombre_chasis)]
            if not coincidencias or self.quantity > coincidencias[0]['disponible']:
                raise UserError('La ubicación o el chasis seleccionado ya no tiene disponibilidad '
                                'para esa cantidad. Consulte nuevamente la disponibilidad.')
            precio, disponible = coincidencias[0]['precio'], coincidencias[0]['disponible']
        self.env['crm.lead.line'].create({
            'lead_id': self.lead_id.id,
            'product_id': self.product_id.id,
            'product_uom_qty': self.quantity,
            'price_unit': precio,
            'disponible': disponible,
            'warehouse_id': elegido.warehouse_id.id,
            'chasis': nombre_chasis,
        })
        return {'type': 'ir.actions.act_window_close'}


class DisponibilidadWizardLine(models.TransientModel):
    _name = 'crm.lead.disponibilidad.wizard.line'
    _description = 'Disponibilidad por almacén (resultado de la consulta)'

    wizard_id = fields.Many2one('crm.lead.disponibilidad.wizard', required=True, ondelete='cascade')
    almacen_codigo = fields.Char(string='Código')
    almacen_nombre = fields.Char(string='Almacén en Incomel')
    chasis = fields.Char(string='Chasis', compute='_compute_chasis', store=True)
    # Cada fila nueva tiene como máximo un chasis; se conserva la relación para compatibilidad.
    chasis_ids = fields.One2many('crm.lead.disponibilidad.wizard.chasis', 'line_id',
                                 string='Chasis disponibles')
    chasis_cantidad = fields.Integer(string='Chasis', compute='_compute_chasis_cantidad')
    es_referencia = fields.Boolean(string='Almacén de referencia',
                                   compute='_compute_es_referencia')
    seleccionado = fields.Boolean(string='Seleccionado', compute='_compute_seleccionado')

    @api.depends('wizard_id.resultado_elegido_id')
    def _compute_seleccionado(self):
        for rec in self:
            rec.seleccionado = rec.wizard_id.resultado_elegido_id == rec

    def action_seleccionar_almacen(self):
        self.ensure_one()
        wiz = self.wizard_id
        if not wiz.consultado or self not in wiz.resultado_ids:
            raise UserError('Consulte nuevamente la disponibilidad antes de elegir el almacén.')
        if wiz.resultado_elegido_id != self:
            wiz.resultado_elegido_id = self
            # Los onchange no se ejecutan automáticamente al pulsar un botón de objeto.
            wiz._onchange_resultado_elegido_id()
        return wiz._reabrir()


    @api.depends('chasis_ids.name')
    def _compute_chasis(self):
        for rec in self:
            rec.chasis = ', '.join(rec.chasis_ids.mapped('name'))

    @api.depends('chasis_ids')
    def _compute_chasis_cantidad(self):
        for rec in self:
            rec.chasis_cantidad = len(rec.chasis_ids)

    @api.depends('warehouse_id', 'wizard_id.almacen_id')
    def _compute_es_referencia(self):
        for rec in self:
            rec.es_referencia = bool(rec.warehouse_id and rec.warehouse_id == rec.wizard_id.almacen_id)
    disponible = fields.Float(string='Disponible', digits='Product Unit')
    precio = fields.Float(string='Precio', digits='Product Price')
    warehouse_id = fields.Many2one('stock.warehouse', string='Almacén local')

    @api.depends('almacen_codigo', 'almacen_nombre', 'disponible')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s (%s) — disponible: %s' % (
                rec.almacen_nombre or rec.almacen_codigo, rec.almacen_codigo or '-', rec.disponible)


class DisponibilidadWizardChasis(models.TransientModel):
    _name = 'crm.lead.disponibilidad.wizard.chasis'
    _description = 'Chasis disponible (resultado de la consulta)'

    line_id = fields.Many2one('crm.lead.disponibilidad.wizard.line', required=True,
                              ondelete='cascade')
    name = fields.Char(string='Chasis', required=True)
