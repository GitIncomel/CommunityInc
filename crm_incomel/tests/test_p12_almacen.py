from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestP12Almacen(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Wh = cls.env['stock.warehouse']
        cls.wh1 = Wh.search([], limit=1)
        cls.wh2 = Wh.create({'name': 'Almacén P12', 'code': 'P12'})
        cls.producto = cls.env['product.product'].create({'name': 'Prod P12', 'sale_ok': True})
        cls.lista = cls.env['product.pricelist'].create({'name': 'Lista P12'})
        cls.lead = cls.env['crm.lead'].create({'name': 'Op P12', 'type': 'opportunity',
                                              'pricelist_id': cls.lista.id})

    def _linea(self, lead, wh=None):
        vals = {'lead_id': lead.id, 'product_id': self.producto.id}
        if wh:
            vals['warehouse_id'] = wh.id
        return self.env['crm.lead.line'].create(vals)

    # p18: el almacén ya no queda fijo; cada línea lleva el suyo.
    def test_primera_linea_no_fija_el_almacen_de_la_oportunidad(self):
        self._linea(self.lead, self.wh1)
        self.assertFalse(self.lead.almacen_id)

    def test_no_se_puede_cambiar_el_almacen_de_la_oportunidad_con_lineas(self):
        self.lead.almacen_id = self.wh1
        self.lead.almacen_id = self.wh2  # sin líneas todavía se puede cambiar
        self._linea(self.lead, self.wh1)
        with self.assertRaisesRegex(UserError, 'mientras tenga líneas'):
            self.lead.almacen_id = self.wh1
        with self.assertRaises(UserError):
            self.lead.almacen_id = False
        self.lead.write({'almacen_id': self.wh2.id})  # mismo valor permitido
        self.assertEqual(self.lead.almacen_id, self.wh2)
        self.lead.line_ids.unlink()
        self.lead.almacen_id = self.wh1
        self.assertEqual(self.lead.almacen_id, self.wh1)

    def test_oportunidad_con_lineas_y_sin_almacen_no_se_puede_modificar(self):
        self._linea(self.lead, self.wh1)
        with self.assertRaises(UserError):
            self.lead.almacen_id = self.wh1

    def test_lineas_de_distintos_almacenes_en_la_misma_oportunidad(self):
        self._linea(self.lead, self.wh1)
        otra = self._linea(self.lead, self.wh2)
        self.assertEqual(self.lead.line_ids.mapped('warehouse_id'), self.wh1 | self.wh2)
        otra.warehouse_id = self.wh1
        self.assertEqual(otra.warehouse_id, self.wh1)

    def test_linea_sin_almacen_toma_el_de_la_oportunidad_como_sugerido(self):
        self.lead.almacen_id = self.wh2
        linea = self._linea(self.lead)
        self.assertEqual(linea.warehouse_id, self.wh2)
        linea.warehouse_id = self.wh1       # ya no se rechaza
        self.assertEqual(linea.warehouse_id, self.wh1)

    def test_asistente_hereda_almacen_de_la_oportunidad_sin_editarlo(self):
        self.lead.almacen_id = self.wh2
        Wizard = self.env['crm.lead.disponibilidad.wizard']
        wiz = Wizard.create({'lead_id': self.lead.id})
        self.assertEqual(wiz.almacen_id, self.wh2)
        with self.assertRaises(UserError):
            wiz.almacen_id = self.wh1
        with self.assertRaises(UserError):
            Wizard.create({'lead_id': self.lead.id, 'almacen_id': self.wh1.id})
        self.assertEqual(self.lead.almacen_id, self.wh2)
        self.lead.almacen_id = self.wh1
        self.assertEqual(wiz.almacen_id, self.wh1)
