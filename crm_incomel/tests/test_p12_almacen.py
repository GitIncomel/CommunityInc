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
        cls.lead = cls.env['crm.lead'].create({'name': 'Op P12', 'type': 'opportunity'})

    def _linea(self, lead, wh=None):
        vals = {'lead_id': lead.id, 'product_id': self.producto.id}
        if wh:
            vals['warehouse_id'] = wh.id
        return self.env['crm.lead.line'].create(vals)

    def test_primera_linea_fija_el_almacen(self):
        self._linea(self.lead, self.wh1)
        self.assertEqual(self.lead.almacen_id, self.wh1)

    def test_no_se_cambia_el_almacen_con_lineas(self):
        self._linea(self.lead, self.wh1)
        with self.assertRaises(UserError):
            self.lead.almacen_id = self.wh2
        with self.assertRaises(UserError):
            self.lead.almacen_id = False

    def test_sin_lineas_se_puede_cambiar(self):
        self.lead.almacen_id = self.wh1
        self.lead.almacen_id = self.wh2
        self.assertEqual(self.lead.almacen_id, self.wh2)

    def test_linea_con_otro_almacen_se_rechaza(self):
        self._linea(self.lead, self.wh1)
        with self.assertRaises(UserError):
            self._linea(self.lead, self.wh2)

    def test_linea_sin_almacen_hereda_el_de_la_oportunidad(self):
        self.lead.almacen_id = self.wh2
        linea = self._linea(self.lead)
        self.assertEqual(linea.warehouse_id, self.wh2)
        with self.assertRaises(UserError):
            linea.warehouse_id = self.wh1

    def test_al_borrar_las_lineas_se_libera(self):
        linea = self._linea(self.lead, self.wh1)
        linea.unlink()
        self.lead.almacen_id = self.wh2
        self.assertEqual(self.lead.almacen_id, self.wh2)

    def test_asistente_toma_y_bloquea_el_almacen(self):
        self.lead.almacen_id = self.wh2
        wiz = self.env['crm.lead.disponibilidad.wizard'].create({'lead_id': self.lead.id})
        self.assertEqual(wiz.almacen_id, self.wh2)
        self.assertTrue(wiz.almacen_bloqueado)
        wiz.almacen_id = self.wh1
        with self.assertRaises(UserError):
            wiz.action_consultar_disponibilidad()
