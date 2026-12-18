from unittest.mock import MagicMock, patch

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

    def execute_kw(self, db, uid, key, model, method, args, kwargs):
        if method == 'fields_get':
            return {'product_uom_id': {'type': 'many2one'}}
        if method == 'search':
            dominio = args[0][0]
            campo, _op, valor = dominio
            if model == 'res.partner':
                return self.partners.get(campo, {}).get(valor, [])
            if model == 'product.pricelist':
                return self.pricelists.get(valor, [])
            if model == 'product.product':
                return self.products.get(campo, {}).get(valor, [])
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

    # ---------------------------------------------------------------- campos
    def test_moneda_sigue_a_la_lista(self):
        self.assertEqual(self.lead.currency_id, self.env.ref('base.USD'))

    def test_precio_viene_de_la_lista(self):
        linea = self.lead.line_ids
        self.assertEqual(linea.price_unit, 80.0)
        self.assertEqual(linea.price_subtotal, 240.0)
        self.assertEqual(linea.product_uom_id, self.producto.uom_id)
        self.assertEqual(self.lead.amount_total_lines, 240.0)

    def test_precio_se_recalcula_al_cambiar_cantidad_y_lista(self):
        self.env['product.pricelist.item'].create({
            'pricelist_id': self.pricelist.id, 'applied_on': '1_product',
            'product_tmpl_id': self.producto.product_tmpl_id.id,
            'compute_price': 'fixed', 'fixed_price': 70.0, 'min_quantity': 10})
        self.lead.line_ids.product_uom_qty = 10
        self.assertEqual(self.lead.line_ids.price_unit, 70.0)
        otra = self.env['product.pricelist'].create({'name': 'Otra'})
        self.lead.pricelist_id = otra
        self.assertEqual(self.lead.line_ids.price_unit, 100.0)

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
            with self.assertRaises(UserError) as cm:
                self.lead.action_confirmar_venta_incomel()
        self.assertIn('cliente', str(cm.exception))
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
            with self.assertRaises(UserError):
                self.lead.action_confirmar_venta_incomel()
        self.assertFalse(remoto.creados)

    def test_producto_no_encontrado_no_crea_nada(self):
        self._activar()
        remoto = FakeRemoto(products={'default_code': {}, 'name': {}})
        with patch(PROXY, side_effect=_factory(remoto)):
            with self.assertRaises(UserError) as cm:
                self.lead.action_confirmar_venta_incomel()
        self.assertIn('Producto T11', str(cm.exception))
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
            with self.assertRaises(UserError):
                self.lead.action_confirmar_venta_incomel()
        self.assertFalse(remoto.creados)

    def test_error_de_red_no_filtra_la_api_key(self):
        self._activar()
        with patch(PROXY, side_effect=OSError('sin red')):
            with self.assertRaises(UserError) as cm:
                self.lead.action_confirmar_venta_incomel()
        self.assertNotIn('SECRETO-123', str(cm.exception))
        self.assertFalse(self.lead.remote_order_id)
