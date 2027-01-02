from unittest.mock import patch

from odoo.tests.common import TransactionCase

from .test_crm_incomel import PROXY, FakeRemoto, _factory


class FakeRemotoAlmacenes(FakeRemoto):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.almacenes = {'code': {'WA': [31], 'WB': [32]}, 'name': {}}
        self.campos_linea = {
            'product_uom_id': {'type': 'many2one'},
            'x_studio_almacen': {'type': 'many2one', 'string': 'Almacen',
                                 'relation': 'stock.warehouse'}}


class TestAlmacenesMixtos(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Wh = cls.env['stock.warehouse']
        cls.wa = Wh.create({'name': 'Almacén A P18', 'code': 'WA'})
        cls.wb = Wh.create({'name': 'Almacén B P18', 'code': 'WB'})
        cls.producto = cls.env['product.product'].create({
            'name': 'Prod P18', 'sale_ok': True, 'default_code': 'P1'})
        cls.partner = cls.env['res.partner'].create({'name': 'Cliente P18', 'vat': 'BE0477472701'})
        cls.pricelist = cls.env['product.pricelist'].create({'name': 'Tarifa'})
        cls.conexion = cls.env['conexion.incomel.conexion'].create({
            'name': 'Incomel', 'url': 'https://x.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'SECRETO-123'})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Op P18', 'type': 'opportunity', 'partner_id': cls.partner.id,
            'pricelist_id': cls.pricelist.id})
        Linea = cls.env['crm.lead.line']
        for wh in (cls.wa, cls.wb):
            Linea.create({'lead_id': cls.lead.id, 'product_id': cls.producto.id,
                          'warehouse_id': wh.id, 'price_unit': 10.0})

    def test_una_orden_con_almacen_por_linea_y_el_de_la_primera_en_la_orden(self):
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('crm_incomel.activar_conexion', 'True')
        params.set_param('crm_incomel.conexion_id', str(self.conexion.id))
        remoto = FakeRemotoAlmacenes()
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()
        self.assertEqual(len(remoto.creados), 1)
        vals = remoto.creados[0][1]
        self.assertEqual(vals['warehouse_id'], 31)
        self.assertEqual([l[2]['x_studio_almacen'] for l in vals['order_line']], [31, 32])

    def test_el_almacen_de_la_oportunidad_sin_lineas_que_lo_usen_no_manda(self):
        otro = self.env['stock.warehouse'].create({'name': 'Otro P18', 'code': 'WC'})
        for referencia, esperado in ((otro, self.wa), (self.wb, self.wb)):
            lead = self.lead.copy({'almacen_id': referencia.id})
            for wh in (self.wa, self.wb):
                self.env['crm.lead.line'].create({
                    'lead_id': lead.id, 'product_id': self.producto.id,
                    'warehouse_id': wh.id, 'price_unit': 10.0})
            self.assertEqual(lead._incomel_almacen_orden(), esperado)

    def test_la_nota_dice_el_almacen_de_cada_linea(self):
        nota = self.lead._incomel_nota_almacenes()
        self.assertIn('varios almacenes', nota)
        self.assertIn(self.wa.display_name, nota)
        self.assertIn(self.wb.display_name, nota)
