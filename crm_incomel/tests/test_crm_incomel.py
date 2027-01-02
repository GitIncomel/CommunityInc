from unittest.mock import MagicMock, patch

import requests

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase

PROXY = 'odoo.addons.conexion_incomel.models.xmlrpc_client.xmlrpc.client.ServerProxy'


class FakeRemoto:
    """Simula el Odoo remoto. Guarda lo que se intenta crear."""

    def __init__(self, partners=None, pricelists=None, products=None, uoms=None):
        self.partners = partners if partners is not None else {'vat': {'BE0477472701': [11]}, 'name': {}}
        self.pricelists = pricelists if pricelists is not None else {'Tarifa': [5]}
        self.products = products if products is not None else {'default_code': {'P1': [21]}, 'name': {}}
        self.uoms = uoms if uoms is not None else {'Units': [1]}
        self.creados = []
        self.campos_orden = ['x_studio_oportunidad_crm', 'x_studio_vendedor_crm',
                             'x_studio_nit_vendendor_crm']
        self.almacenes = {'code': {'WH1': [31]}, 'name': {}}

    def execute_kw(self, db, uid, key, model, method, args, kwargs):
        if method == 'fields_get':
            if model == 'sale.order':
                return {k: {'type': 'char'} for k in self.campos_orden}
            return getattr(self, 'campos_linea', {'product_uom_id': {'type': 'many2one'}})
        if method == 'search':
            dominio = args[0][0]
            campo, _op, valor = dominio
            if model == 'res.partner':
                return self.partners.get(campo, {}).get(valor, [])
            if model == 'product.pricelist':
                return self.pricelists.get(valor, [])
            if model == 'product.product':
                return self.products.get(campo, {}).get(valor, [])
            if model == 'stock.warehouse':
                return self.almacenes.get(campo, {}).get(valor, [])
            if model == 'uom.uom':
                return self.uoms.get(valor, [])
        if method == 'create':
            self.creados.append((model, args[0]))
            return 99
        if method == 'read':
            return [{'id': args[0][0], 'name': 'S00099'}]
        raise AssertionError('Llamada inesperada %s.%s' % (model, method))


def _factory(remoto):
    common = MagicMock()
    common.authenticate.return_value = 7
    obj = MagicMock()
    obj.execute_kw.side_effect = remoto.execute_kw

    def factory(url, **kw):
        return common if url.endswith('/common') else obj
    return factory


class TestCrmIncomel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conexion = cls.env['conexion.incomel.conexion'].create({
            'name': 'Incomel', 'url': 'https://x.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'SECRETO-123'})
        cls.pricelist = cls.env['product.pricelist'].create({
            'name': 'Tarifa', 'currency_id': cls.env.ref('base.USD').id})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Cliente Prueba', 'vat': 'BE0477472701'})
        cls.producto = cls.env['product.product'].create({
            'name': 'Producto T11', 'default_code': 'P1', 'list_price': 100.0,
            'taxes_id': [(5, 0, 0)]})
        cls.env['product.pricelist.item'].create({
            'pricelist_id': cls.pricelist.id, 'applied_on': '1_product',
            'product_tmpl_id': cls.producto.product_tmpl_id.id,
            'compute_price': 'fixed', 'fixed_price': 80.0})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Oportunidad T11', 'type': 'opportunity',
            'partner_id': cls.partner.id, 'pricelist_id': cls.pricelist.id,
            'line_ids': [(0, 0, {'product_id': cls.producto.id, 'product_uom_qty': 3})]})

    def _activar(self, activa=True):
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('crm_incomel.activar_conexion', 'True' if activa else '')
        params.set_param('crm_incomel.conexion_id', str(self.conexion.id))

    def _configurar_almacen_antes_de_lineas(self, almacen):
        self.lead.line_ids.unlink()
        self.lead.almacen_id = almacen
        self.env['crm.lead.line'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id, 'product_uom_qty': 3})

    # ---------------------------------------------------------------- campos
    def test_moneda_sigue_a_la_lista(self):
        self.assertEqual(self.lead.currency_id, self.env.ref('base.USD'))

    def test_precio_viene_de_la_lista(self):
        linea = self.lead.line_ids
        self.assertEqual(linea.price_unit, 80.0)
        self.assertEqual(linea.price_subtotal, 240.0)
        self.assertEqual(linea.product_uom_id, self.producto.uom_id)
        self.assertEqual(self.lead.amount_total_lines, 240.0)

    def test_precio_se_recalcula_al_cambiar_cantidad_y_lista_esta_bloqueada(self):
        self.env['product.pricelist.item'].create({
            'pricelist_id': self.pricelist.id, 'applied_on': '1_product',
            'product_tmpl_id': self.producto.product_tmpl_id.id,
            'compute_price': 'fixed', 'fixed_price': 70.0, 'min_quantity': 10})
        self.lead.line_ids.product_uom_qty = 10
        self.assertEqual(self.lead.line_ids.price_unit, 70.0)
        otra = self.env['product.pricelist'].create({'name': 'Otra'})
        with self.assertRaisesRegex(UserError, 'No se puede cambiar la lista de precios'):
            self.lead.pricelist_id = otra
        self.assertEqual(self.lead.line_ids.price_unit, 70.0)

    def test_descuento_en_subtotal(self):
        self.lead.line_ids.discount = 50
        self.assertEqual(self.lead.line_ids.price_subtotal, 120.0)

    def test_impuestos_en_total(self):
        impuesto = self.env['account.tax'].create({
            'name': 'IVA T11', 'amount': 10, 'amount_type': 'percent',
            'type_tax_use': 'sale'})
        self.lead.line_ids.tax_ids = impuesto
        self.assertEqual(self.lead.line_ids.price_subtotal, 240.0)
        self.assertEqual(self.lead.line_ids.price_total, 264.0)

    def test_acl_modelo_nuevo(self):
        acl = self.env['ir.model.access'].search([('model_id.model', '=', 'crm.lead.line')])
        self.assertTrue(acl)

    # -------------------------------------------------------------- ajustes
    def test_ajustes_exigen_conexion_si_activo(self):
        ajustes = self.env['res.config.settings'].create({
            'crm_incomel_activar_conexion': True})
        with self.assertRaises(ValidationError):
            ajustes.set_values()

    def test_ajustes_guardan_en_parametros(self):
        ajustes = self.env['res.config.settings'].create({
            'crm_incomel_activar_conexion': True,
            'crm_incomel_conexion_id': self.conexion.id})
        ajustes.set_values()
        self.assertTrue(self.lead._conexion_incomel_activa())
        self.assertEqual(self.lead._conexion_incomel_id(), self.conexion.id)

    # --------------------------------------------------------------- botón
    def test_boton_con_conexion_desactivada(self):
        self._activar(False)
        self.assertFalse(self.lead.conexion_incomel_activa)
        with self.assertRaises(UserError):
            self.lead.action_confirmar_venta_incomel()

    def test_boton_crea_orden_y_escribe_chatter(self):
        self._activar()
        remoto = FakeRemoto()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertEqual(len(remoto.creados), 1)
        modelo, vals = remoto.creados[0]
        self.assertEqual(modelo, 'sale.order')  # orden de venta, no oportunidad
        self.assertEqual(vals['partner_id'], 11)
        self.assertEqual(vals['pricelist_id'], 5)
        linea = vals['order_line'][0][2]
        self.assertEqual((linea['product_id'], linea['product_uom_qty'], linea['price_unit']),
                         (21, 3.0, 80.0))
        self.assertEqual(self.lead.remote_order_id, 99)
        self.assertEqual(self.lead.remote_order_name, 'S00099')
        mensajes = self.lead.message_ids.mapped('body')
        self.assertTrue(any('S00099' in str(m) for m in mensajes))
        self.assertFalse(any('SECRETO-123' in str(m) for m in mensajes))

    def test_boton_no_duplica_la_orden(self):
        self._activar()
        remoto = FakeRemoto()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
            with self.assertRaises(UserError):
                self.lead.action_confirmar_venta_incomel()
        self.assertEqual(len(remoto.creados), 1)

    def test_cliente_no_encontrado_no_crea_nada(self):
        self._activar()
        remoto = FakeRemoto(partners={'vat': {}, 'name': {}})
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
            self.assertEqual(self.lead.estado_venta, 'fallido')
        self.assertIn('cliente', self.lead.error_envio)
        self.assertFalse(remoto.creados)
        self.assertFalse(self.lead.remote_order_id)

    def test_cliente_por_nombre_si_no_hay_nit(self):
        self._activar()
        self.partner.vat = False
        remoto = FakeRemoto(partners={'name': {'Cliente Prueba': [12]}})
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertEqual(remoto.creados[0][1]['partner_id'], 12)

    def test_cliente_ambiguo_no_crea_nada(self):
        self._activar()
        remoto = FakeRemoto(partners={'vat': {'BE0477472701': [11, 12]}, 'name': {}})
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
            self.assertEqual(self.lead.estado_venta, 'fallido')
        self.assertFalse(remoto.creados)

    def test_producto_no_encontrado_no_crea_nada(self):
        self._activar()
        remoto = FakeRemoto(products={'default_code': {}, 'name': {}})
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
            self.assertEqual(self.lead.estado_venta, 'fallido')
        self.assertIn('Producto T11', self.lead.error_envio)
        self.assertFalse(remoto.creados)

    def test_producto_por_nombre_si_no_hay_referencia(self):
        self._activar()
        remoto = FakeRemoto(products={'default_code': {}, 'name': {'Producto T11': [33]}})
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertEqual(remoto.creados[0][1]['order_line'][0][2]['product_id'], 33)

    def test_lista_de_precios_no_encontrada(self):
        self._activar()
        remoto = FakeRemoto(pricelists={})
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
            self.assertEqual(self.lead.estado_venta, 'fallido')
        self.assertFalse(remoto.creados)

    def test_error_de_red_no_filtra_la_api_key(self):
        self._activar()
        with patch(PROXY, side_effect=OSError('sin red')):
            self.lead.action_confirmar_venta_incomel()
            self.assertEqual(self.lead.estado_venta, 'fallido')
        self.assertNotIn('SECRETO-123', self.lead.error_envio)
        self.assertFalse(self.lead.remote_order_id)

    def test_p6_numero_de_lead_consecutivo(self):
        a = self.env['crm.lead'].create({'name': 'A6'})
        b = self.env['crm.lead'].create({'name': 'B6'})
        self.assertTrue(a.numero_lead and b.numero_lead)
        self.assertNotEqual(a.numero_lead, b.numero_lead)
        self.assertFalse(a.copy().numero_lead == a.numero_lead)

    def test_p6_confirmar_envia_numero_vendedor_nit_y_almacen(self):
        self._activar()
        usuario = self.env.user
        usuario.partner_id.vat = 'NIT-VEND-1'
        self.lead.user_id = usuario
        almacen = self.env['stock.warehouse'].search([], limit=1)
        almacen.code = 'WH1'
        self._configurar_almacen_antes_de_lineas(almacen)
        remoto = FakeRemoto()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        vals = remoto.creados[0][1]
        self.assertEqual(vals['warehouse_id'], 31)
        self.assertEqual(vals['pricelist_id'], 5)
        self.assertEqual(vals['x_studio_oportunidad_crm'], self.lead.numero_lead)
        self.assertEqual(vals['x_studio_vendedor_crm'], usuario.name)
        self.assertEqual(vals['x_studio_nit_vendendor_crm'], 'NIT-VEND-1')

    def test_p6_campos_remotos_inexistentes_se_omiten_y_se_avisa(self):
        self._activar()
        self.lead.user_id = self.env.user
        remoto = FakeRemoto()
        remoto.campos_orden = ['x_studio_oportunidad_crm']
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        vals = remoto.creados[0][1]
        self.assertIn('x_studio_oportunidad_crm', vals)
        self.assertNotIn('x_studio_vendedor_crm', vals)
        self.assertTrue(any('x_studio_vendedor_crm' in str(m)
                            for m in self.lead.message_ids.mapped('body')))

    def test_p6_almacen_inexistente_en_remoto_no_crea_orden(self):
        self._activar()
        almacen = self.env['stock.warehouse'].search([], limit=1)
        self._configurar_almacen_antes_de_lineas(almacen)
        remoto = FakeRemoto()
        remoto.almacenes = {'code': {}, 'name': {}}
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
            self.assertEqual(self.lead.estado_venta, 'fallido')
        self.assertFalse(remoto.creados)

    # ---- parte 7
    def _remoto7(self):
        remoto = FakeRemoto()
        remoto.campos_orden.append('x_studio_nro_autorizacion_netfinance')
        remoto.campos_linea = {
            'product_uom_id': {'type': 'many2one'},
            'x_studio_almacen': {'type': 'many2one', 'string': 'Almacen', 'relation': 'stock.warehouse'},
            'x_studio_chasis': {'type': 'char', 'string': 'Chasis'}}
        return remoto

    def _credito(self):
        self.lead.pricelist_id.name = 'CRÉDITO (GTQ)'
        self.assertTrue(self.lead.es_lista_credito)

    def test_p7_lista_credito_detectada_sin_tildes_ni_mayusculas(self):
        self.lead.pricelist_id.name = 'Contado (GTQ)'
        self.assertFalse(self.lead.es_lista_credito)
        self.lead.pricelist_id.name = 'credito (GTQ)'
        self.assertTrue(self.lead.es_lista_credito)

    def test_p7_envia_autorizacion_almacen_y_chasis(self):
        self._activar()
        self._credito()
        self.lead.netfinance_auth = 'AUT-123'
        almacen = self.env['stock.warehouse'].search([], limit=1)
        almacen.code = 'WH1'
        self.lead.line_ids.write({'warehouse_id': almacen.id, 'chasis': 'CH-9', 'product_uom_qty': 1})
        remoto = self._remoto7()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        vals = remoto.creados[0][1]
        self.assertEqual(vals['x_studio_nro_autorizacion_netfinance'], 'AUT-123')
        linea = vals['order_line'][0][2]
        self.assertEqual((linea['x_studio_almacen'], linea['x_studio_chasis']), (31, 'CH-9'))
        self.assertEqual(self.lead.estado_venta, 'confirmado')

    def test_p7_sin_lista_credito_no_envia_autorizacion(self):
        self._activar()
        self.lead.pricelist_id.name = 'Contado (GTQ)'
        self.lead.netfinance_auth = 'AUT-123'
        remoto = self._remoto7()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertNotIn('x_studio_nro_autorizacion_netfinance', remoto.creados[0][1])

    def test_p8_confirmar_con_chasis_vacio_no_da_error(self):
        # Antes: AttributeError «_incomel_avisos_envio» al confirmar (chasis vacío o no).
        self._activar()
        self.lead.line_ids.write({'chasis': False})
        remoto = self._remoto7()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertEqual(self.lead.estado_venta, 'confirmado')
        self.assertFalse(self.lead.error_envio)
        self.assertNotIn('x_studio_chasis', remoto.creados[0][1]['order_line'][0][2])

    def test_p8_sin_campo_remoto_de_chasis_no_bloquea(self):
        self._activar()
        self.lead.line_ids.write({'chasis': 'CH-1', 'product_uom_qty': 1})
        remoto = self._remoto7()
        del remoto.campos_linea['x_studio_chasis']
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertEqual(self.lead.estado_venta, 'confirmado')

    def test_p7_envio_fallido_guarda_error_y_confirmado_bloquea(self):
        self._activar()
        remoto = FakeRemoto(partners={'vat': {}, 'name': {}})
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertEqual(self.lead.estado_venta, 'fallido')
        self.assertIn('cliente', self.lead.error_envio)
        remoto = FakeRemoto()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()   # reintento
        self.assertEqual(self.lead.estado_venta, 'confirmado')
        self.assertFalse(self.lead.error_envio)
        with self.assertRaises(UserError):
            self.lead.netfinance_auth = 'X'
        with self.assertRaises(UserError):
            self.lead.line_ids.write({'product_uom_qty': 9})
        with self.assertRaises(UserError):
            self.lead.line_ids.unlink()

    def test_p6_wizard_muestra_disponible_del_almacen_elegido(self):
        almacen = self.env['stock.warehouse'].search([], limit=1)
        self._configurar_almacen_antes_de_lineas(almacen)
        wiz = self.env['crm.lead.disponibilidad.wizard'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id})
        self.env['crm.lead.disponibilidad.wizard.line'].create({
            'wizard_id': wiz.id, 'warehouse_id': almacen.id, 'disponible': 7.0})
        self.assertEqual(wiz.disponible_almacen, 7.0)



HTTP = 'odoo.addons.crm_incomel.models.crm_lead.requests'
MUESTRA = {
    'success': True, 'precio': 1999.0, 'moneda': 'GTQ',
    'result': [
        {'ubicacion': 'CENTRAL', 'codigo_corto_ubicacion': 'CENTR', 'ubicacion_inventario': 'CENTR/Existencias',
         'id_ubicacion': 8, 'stock': 3.0, 'precio': 1999.0},
        {'ubicacion': 'JAPON ESCUINTLA', 'codigo_corto_ubicacion': 'JESCU', 'ubicacion_inventario': 'JESCU/Existencias',
         'id_ubicacion': 9, 'stock': 5.0, 'precio': 1899.0}]}


def _resp(status, body):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = body
    return r


def _http(post=None, get=None):
    """Módulo requests simulado: conserva la excepción real para los except."""
    m = MagicMock()
    m.RequestException = requests.RequestException
    m.Timeout = requests.Timeout
    m.post.side_effect = post
    m.get.side_effect = get
    return m


ADAPTADOR = ('odoo.addons.crm_incomel.models.crm_lead.CrmLead.'
             '_incomel_get_precio_ubicaciones')


class TestDisponibilidadIncomel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conexion = cls.env['conexion.incomel.conexion'].create({
            'name': 'Incomel', 'url': 'https://x.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'SECRETO-123'})
        cls.pricelist = cls.env['product.pricelist'].create({'name': 'Tarifa D'})
        cls.producto = cls.env['product.product'].create({
            'name': 'Producto D', 'barcode': '7501234567890', 'list_price': 10.0})
        cls.wh1 = cls.env['stock.warehouse'].create({'name': 'Bodega Norte', 'code': 'BN'})
        cls.wh2 = cls.env['stock.warehouse'].create({'name': 'Bodega Sur', 'code': 'BS'})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Oportunidad D', 'type': 'opportunity', 'pricelist_id': cls.pricelist.id})
        params = cls.env['ir.config_parameter'].sudo()
        params.set_param('crm_incomel.activar_conexion', 'True')
        params.set_param('crm_incomel.conexion_id', str(cls.conexion.id))
        cls.respuesta = {'price': 55.5, 'ubicaciones': [
            {'almacen_codigo': 'BN', 'almacen_nombre': 'X', 'disponible': 12.0},
            {'almacen_codigo': 'ZZ', 'almacen_nombre': 'Bodega Sur', 'disponible': 4.0},
            {'almacen_codigo': 'QQ', 'almacen_nombre': 'Inexistente', 'disponible': 1.0}]}

    def setUp(self):
        super().setUp()
        from odoo.addons.crm_incomel.models import crm_lead
        crm_lead._TOKEN_CACHE.clear()

    def _api(self, url='', usuario='svc', clave='CLAVE-API-XYZ'):
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('crm_incomel.api_url', url)
        params.set_param('crm_incomel.api_user', usuario)
        params.set_param('crm_incomel.api_password', clave)

    def _wizard(self, qty=2.0):
        return self.env['crm.lead.disponibilidad.wizard'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id, 'quantity': qty})

    def test_campos_de_linea(self):
        linea = self.env['crm.lead.line'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id,
            'disponible': 3.0, 'warehouse_id': self.wh1.id})
        self.assertEqual(linea.barcode, '7501234567890')
        self.assertEqual(linea.disponible, 3.0)
        self.assertEqual(linea.warehouse_id, self.wh1)

    def test_abrir_wizard_y_conexion_inactiva(self):
        with self.assertRaisesRegex(UserError, 'Seleccione el almacén'):
            self.lead.action_abrir_disponibilidad_incomel()
        self.lead.almacen_id = self.wh1
        accion = self.lead.action_abrir_disponibilidad_incomel()
        self.assertEqual(accion['res_model'], 'crm.lead.disponibilidad.wizard')
        self.env['ir.config_parameter'].sudo().set_param('crm_incomel.activar_conexion', '')
        with self.assertRaises(UserError):
            self.lead.action_abrir_disponibilidad_incomel()

    def test_consultar_y_agregar(self):
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self.respuesta) as mock:
            wiz.action_consultar_disponibilidad()
        mock.assert_called_once_with(self.pricelist, '7501234567890', 2.0, None)
        self.assertEqual(wiz.price, 55.5)
        self.assertEqual(len(wiz.resultado_ids), 3)
        por_codigo = {r.almacen_codigo: r for r in wiz.resultado_ids}
        self.assertEqual(por_codigo['BN'].warehouse_id, self.wh1)   # por código
        self.assertEqual(por_codigo['ZZ'].warehouse_id, self.wh2)   # por nombre
        self.assertFalse(por_codigo['QQ'].warehouse_id)
        wiz.resultado_elegido_id = por_codigo['ZZ']
        wiz.action_agregar_linea()
        linea = self.lead.line_ids
        self.assertEqual(len(linea), 1)
        self.assertEqual((linea.price_unit, linea.disponible, linea.warehouse_id, linea.product_uom_qty),
                         (55.5, 4.0, self.wh2, 2.0))

    def test_almacen_sin_correspondencia(self):
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self.respuesta):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_elegido_id = wiz.resultado_ids.filtered(lambda r: r.almacen_codigo == 'QQ')
        with self.assertRaisesRegex(UserError, 'No existe en este sistema un almacén'):
            wiz.action_agregar_linea()
        self.assertFalse(self.lead.line_ids)

    def test_agregar_sin_elegir(self):
        with self.assertRaises(UserError):
            self._wizard().action_agregar_linea()

    def test_sin_codigo_de_barras_y_sin_ubicaciones(self):
        sin_codigo = self.env['product.product'].create({'name': 'Sin código'})
        wiz = self.env['crm.lead.disponibilidad.wizard'].create({
            'lead_id': self.lead.id, 'product_id': sin_codigo.id})
        with self.assertRaisesRegex(UserError, 'código de barras'):
            wiz.action_consultar_disponibilidad()
        with patch(ADAPTADOR, return_value={'price': 1.0, 'ubicaciones': []}):
            wiz = self._wizard()
            wiz.action_consultar_disponibilidad()
            self.assertFalse(wiz.consultado)
            self.assertIn('No se encontró disponibilidad', wiz.aviso)

    # ------------------------------------------------------------ API HTTP
    def test_ajustes_api_se_guardan_como_parametros(self):
        ajustes = self.env['res.config.settings'].create({
            'crm_incomel_api_url': 'https://api.example.com/api/v1',
            'crm_incomel_api_user': 'svc', 'crm_incomel_api_password': 'CLAVE-API-XYZ'})
        ajustes.set_values()
        params = self.env['ir.config_parameter'].sudo()
        self.assertEqual(params.get_param('crm_incomel.api_url'), 'https://api.example.com/api/v1')
        self.assertEqual(params.get_param('crm_incomel.api_user'), 'svc')
        self.assertEqual(params.get_param('crm_incomel.api_password'), 'CLAVE-API-XYZ')

    def test_api_sin_credenciales(self):
        self._api(usuario='', clave='')
        with self.assertRaisesRegex(UserError, 'Faltan el usuario'):
            self.lead._incomel_get_precio_ubicaciones(self.pricelist, '123', 1.0)

    def test_api_200_url_por_defecto_y_mapeo(self):
        self._api()
        lista = self.env['product.pricelist'].create({'name': 'CRÉDITO (GTQ)'})
        http = _http(post=[_resp(200, {'access_token': 'T1', 'expires_in': 3600})],
                     get=[_resp(200, MUESTRA)])
        with patch(HTTP, http):
            res = self.lead._incomel_get_precio_ubicaciones(lista, '195174036686', 2.0)
        self.assertEqual(http.post.call_args[0][0], 'https://x.example.com/api/v1/token')
        self.assertEqual(http.post.call_args[1]['data'], {'username': 'svc', 'password': 'CLAVE-API-XYZ'})
        self.assertEqual(http.post.call_args[1]['timeout'], 20)
        args, kw = http.get.call_args
        self.assertEqual(args[0], 'https://x.example.com/api/v1/precio_producto_ubicaciones')
        self.assertEqual(kw['params'], {'lista_precio': 'CRÉDITO', 'codigo_barras': '195174036686',
                                        'cantidad': 2.0})
        self.assertEqual(kw['headers'], {'Authorization': 'Bearer T1'})
        self.assertEqual(kw['timeout'], 20)
        self.assertEqual(res['price'], 1999.0)
        self.assertEqual(res['ubicaciones'][1], {
            'almacen_codigo': 'JESCU', 'almacen_nombre': 'JAPON ESCUINTLA',
            'disponible': 5.0, 'precio': 1899.0, 'chasis': ''})

    def test_api_url_configurada_y_token_en_cache(self):
        self._api(url='https://api.example.com/api/v1/')
        http = _http(post=[_resp(200, {'access_token': 'T1', 'expires_in': 3600})],
                     get=[_resp(200, MUESTRA), _resp(200, MUESTRA)])
        with patch(HTTP, http):
            self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
            self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
        self.assertEqual(http.post.call_count, 1)  # segundo uso: token en memoria
        self.assertEqual(http.get.call_args[0][0],
                         'https://api.example.com/api/v1/precio_producto_ubicaciones')

    def test_api_token_vencido_se_renueva(self):
        self._api()
        http = _http(post=[_resp(200, {'access_token': 'T1', 'expires_in': 30}),
                           _resp(200, {'access_token': 'T2', 'expires_in': 3600})],
                     get=[_resp(200, MUESTRA), _resp(200, MUESTRA)])
        with patch(HTTP, http):  # expires_in 30 < 60: ya vencido para el caché
            self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
            self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
        self.assertEqual(http.post.call_count, 2)

    def test_api_401_reintenta_con_token_nuevo(self):
        self._api()
        http = _http(post=[_resp(200, {'access_token': 'VIEJO', 'expires_in': 3600}),
                           _resp(200, {'access_token': 'NUEVO', 'expires_in': 3600})],
                     get=[_resp(401, {'detail': 'x'}), _resp(200, MUESTRA)])
        with patch(HTTP, http):
            res = self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
        self.assertEqual(http.post.call_count, 2)
        self.assertEqual(http.get.call_args[1]['headers'], {'Authorization': 'Bearer NUEVO'})
        self.assertEqual(res['price'], 1999.0)

    def test_api_401_dos_veces_da_error(self):
        self._api()
        http = _http(post=[_resp(200, {'access_token': 'A', 'expires_in': 3600}),
                           _resp(200, {'access_token': 'B', 'expires_in': 3600})],
                     get=[_resp(401, {}), _resp(401, {})])
        with patch(HTTP, http):
            with self.assertRaisesRegex(UserError, 'rechazó la sesión'):
                self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
        self.assertEqual(http.get.call_count, 2)

    def test_api_404_muestra_el_detalle(self):
        self._api()
        http = _http(post=[_resp(200, {'access_token': 'T', 'expires_in': 3600})],
                     get=[_resp(404, {'detail': 'No existe el producto con ese código de barras'})])
        with patch(HTTP, http):
            with self.assertRaisesRegex(UserError, 'No existe el producto con ese código'):
                self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)

    def test_api_login_rechazado_y_red_sin_filtrar_clave(self):
        self._api()
        http = _http(post=[_resp(401, {'detail': 'Incorrect'})])
        with patch(HTTP, http):
            with self.assertRaisesRegex(UserError, 'rechazó el usuario o la clave') as cm:
                self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
        self.assertNotIn('CLAVE-API-XYZ', self.lead.error_envio)
        http = _http(post=[requests.ConnectionError('CLAVE-API-XYZ boom')])
        with patch(HTTP, http):
            with self.assertRaisesRegex(UserError, 'No se pudo conectar') as cm:
                self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0)
        self.assertNotIn('CLAVE-API-XYZ', self.lead.error_envio)
        http = _http(post=[_resp(200, {'access_token': 'T', 'expires_in': 3600})],
                     get=[requests.Timeout('lento')])
        with patch(HTTP, http):
            with self.assertRaisesRegex(UserError, 'No se pudo conectar'):
                self.lead._incomel_get_precio_ubicaciones(self.pricelist, '2', 1.0)

    def test_agregar_linea_usa_el_precio_de_la_fila(self):
        self._api()
        wh = self.env['stock.warehouse'].create({'name': 'Japon Escuintla', 'code': 'JESCU'})
        http = _http(post=[_resp(200, {'access_token': 'T', 'expires_in': 3600})],
                     get=[_resp(200, MUESTRA)])
        wiz = self._wizard()
        with patch(HTTP, http):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_elegido_id = wiz.resultado_ids.filtered(lambda r: r.almacen_codigo == 'JESCU')
        wiz.action_agregar_linea()
        linea = self.lead.line_ids
        self.assertEqual((linea.price_unit, linea.disponible, linea.warehouse_id),
                         (1899.0, 5.0, wh))

    # ------------------------------------------------------------ parte 4 (1.3.0)
    def test_p4_lista_de_precios_queda_fija_con_lineas(self):
        lista2 = self.env['product.pricelist'].create({'name': 'Otra lista'})
        lead = self.env['crm.lead'].create({
            'name': 'Sin líneas', 'type': 'opportunity', 'pricelist_id': self.pricelist.id,
            'partner_id': self.env['res.partner'].create({'name': 'Cli P4'}).id})
        lead.partner_id.property_product_pricelist = lista2
        lead._compute_pricelist_id()
        self.assertEqual(lead.pricelist_id, lista2)           # sin líneas sigue al cliente
        self.env['crm.lead.line'].create({'lead_id': lead.id, 'product_id': self.producto.id})
        lead.partner_id.property_product_pricelist = self.pricelist
        lead._compute_pricelist_id()
        self.assertEqual(lead.pricelist_id, lista2)           # con líneas ya no cambia solo

    def test_p4_vista_lista_de_precios_solo_lectura_con_lineas(self):
        vista = self.env.ref('crm_incomel.crm_lead_view_form_incomel')
        self.assertIn('readonly="remote_order_id or line_ids or estado_venta ==', vista.arch_db)

    def test_p4_almacen_en_oportunidad(self):
        self.lead.almacen_id = self.wh1
        self.assertEqual(self.lead.almacen_id, self.wh1)
        self.assertEqual(self.env['crm.lead']._fields['almacen_id'].comodel_name, 'stock.warehouse')
        self.assertEqual(self.env['crm.lead']._fields['almacen_id'].string, 'Almacén')

    def test_p4_chasis_solo_lectura_en_la_linea(self):
        campo = self.env['crm.lead.line']._fields['chasis']
        self.assertEqual((campo.type, campo.string, campo.readonly), ('char', 'Chasis', True))
        arch = self.env.ref('crm_incomel.crm_lead_view_form_incomel').arch_db
        self.assertEqual(arch.count('<field name="chasis"/>'), 2)
        self.assertLess(arch.index('name="product_id"'), arch.index('name="chasis"'))
        self.assertLess(arch.index('name="chasis"'), arch.index('name="barcode"'))

    def test_p4_wizard_toma_el_almacen_de_la_oportunidad(self):
        self.assertFalse(self._wizard().almacen_id)
        self.lead.almacen_id = self.wh2
        wiz = self._wizard()
        self.assertEqual(wiz.almacen_id, self.wh2)
        with self.assertRaises(UserError):
            wiz.almacen_id = self.wh1
        self.assertEqual(wiz.almacen_id, self.wh2)
        self.assertEqual(self.lead.almacen_id, self.wh2)
        arch = self.env.ref('crm_incomel.crm_lead_disponibilidad_wizard_form').arch_db
        self.assertRegex(arch, r'<field name="almacen_id"[^>]*readonly="1"')
        self.assertNotIn('name="resultado_elegido_id" widget="radio"', arch)
        self.assertIn('name="action_seleccionar_almacen"', arch)

    def test_p4_muestra_todas_las_ubicaciones_con_la_del_almacen_primero(self):
        # p14: el almacén elegido es solo referencia; ya no filtra.
        self.lead.almacen_id = self.wh2
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self.respuesta):
            wiz.action_consultar_disponibilidad()
        self.assertEqual(len(wiz.resultado_ids), len(self.respuesta['ubicaciones']))
        self.assertEqual(wiz.resultado_ids[0].warehouse_id, self.wh2)
        self.assertFalse(wiz.resultado_elegido_id)   # selección explícita

    def test_p5_almacen_se_envia_como_referencia(self):
        self._api()
        http = _http(post=[_resp(200, {'access_token': 'T', 'expires_in': 3600})],
                     get=[_resp(200, MUESTRA), _resp(200, MUESTRA)])
        with patch(HTTP, http):
            self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0, 'BN')
            self.assertEqual(http.get.call_args[1]['params']['almacen'], 'BN')
            self.assertEqual(http.get.call_args[1]['params']['cantidad'], 1.0)
            self.lead._incomel_get_precio_ubicaciones(self.pricelist, '1', 1.0, None)
            self.assertNotIn('almacen', http.get.call_args[1]['params'])

    def test_p5_ya_no_existe_el_ajuste_enviar_almacen(self):
        self.assertNotIn('crm_incomel_enviar_almacen', self.env['res.config.settings']._fields)

    def test_p5_probar_conexion_exitosa(self):
        self._api()
        http = _http(post=[_resp(200, {'access_token': 'T', 'expires_in': 3600})],
                     get=[_resp(200, [])])
        with patch(HTTP, http):
            res = self.env['crm.lead'].action_probar_api_disponibilidad()
        self.assertEqual(res['params']['type'], 'success')
        self.assertEqual(http.get.call_args[1]['headers']['Authorization'], 'Bearer T')

    def test_p5_probar_conexion_clave_incorrecta_y_sin_mostrar_clave(self):
        self._api()
        http = _http(post=[_resp(401, {})])
        with patch(HTTP, http):
            res = self.env['crm.lead'].action_probar_api_disponibilidad()
        self.assertEqual(res['params']['type'], 'danger')
        self.assertIn('401', res['params']['message'])

    def test_p5_probar_conexion_sin_red(self):
        import requests
        self._api()
        http = _http(post=[requests.Timeout()])
        with patch(HTTP, http):
            res = self.env['crm.lead'].action_probar_api_disponibilidad()
        self.assertEqual(res['params']['type'], 'danger')

    def test_p4_chasis_de_la_api_llega_a_la_linea(self):
        muestra = {'precio': 10.0, 'result': [
            dict(MUESTRA['result'][0], numeros_chasis=['CH-001', 'CH-002'], codigo_corto_ubicacion='BN'),
            dict(MUESTRA['result'][1], codigo_corto_ubicacion='BS')]}   # sin «numeros_chasis»
        self._api()
        http = _http(post=[_resp(200, {'access_token': 'T', 'expires_in': 3600})],
                     get=[_resp(200, muestra)])
        wiz = self._wizard()
        with patch(HTTP, http):
            wiz.action_consultar_disponibilidad()
        filas = wiz.resultado_ids.filtered(lambda r: r.almacen_codigo == 'BN')
        self.assertEqual(filas.mapped('chasis'), ['CH-001', 'CH-002'])
        self.assertEqual(filas.mapped('disponible'), [1.0, 1.0])
        self.assertFalse(wiz.resultado_ids.filtered(lambda r: r.almacen_codigo == 'BS').chasis)
        filas[1].action_seleccionar_almacen()
        self.assertEqual(wiz.quantity, 1.0)
        with patch(HTTP, _http(get=[_resp(200, muestra)])):
            wiz.action_agregar_linea()
        self.assertEqual(self.lead.line_ids.chasis, 'CH-002')

    def test_p4_linea_sin_chasis_queda_vacia(self):
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self.respuesta):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_elegido_id = wiz.resultado_ids.filtered(lambda r: r.almacen_codigo == 'BN')
        wiz.action_agregar_linea()
        self.assertFalse(self.lead.line_ids.chasis)

