from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged
from odoo.addons.crm_incomel.models.crm_lead import DOMINIO_LISTA_PERMITIDA

ADAPTADOR = 'odoo.addons.crm_incomel.models.crm_lead.CrmLead._incomel_get_precio_ubicaciones'


@tagged('post_install', '-at_install')
class TestP19ListaPrecios(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Lista = cls.env['product.pricelist']
        cls.lista_a = Lista.create({'name': 'Tarifa P19 A'})
        cls.lista_b = Lista.create({'name': 'Tarifa P19 B'})
        cls.prohibida = Lista.create({'name': 'Predeterminado (GTQ)', 'sequence': 0})
        cls.prohibida_base = Lista.create({'name': 'Predeterminado', 'sequence': 0})
        cls.producto = cls.env['product.product'].create({'name': 'Producto P19', 'barcode': 'P19-0001'})
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.lead = cls.env['crm.lead'].create({'name': 'Oportunidad P19', 'type': 'opportunity',
                                                'pricelist_id': cls.lista_a.id, 'almacen_id': cls.wh.id})

    def test_editable_hasta_primera_linea_y_luego_al_eliminar_todas(self):
        self.lead.pricelist_id = self.lista_b
        self.assertEqual(self.lead.pricelist_id, self.lista_b)
        linea = self.env['crm.lead.line'].create({'lead_id': self.lead.id, 'product_id': self.producto.id})
        with self.assertRaisesRegex(UserError, 'No se puede cambiar la lista de precios'):
            self.lead.pricelist_id = self.lista_a
        with self.assertRaises(UserError):
            self.lead.pricelist_id = False
        self.lead.write({'pricelist_id': self.lista_b.id})
        linea.unlink()
        self.lead.pricelist_id = self.lista_a
        self.assertEqual(self.lead.pricelist_id, self.lista_a)

    def test_predeterminado_no_se_puede_seleccionar(self):
        permitidas = self.env['product.pricelist'].search(DOMINIO_LISTA_PERMITIDA)
        for lista in self.prohibida | self.prohibida_base:
            self.assertNotIn(lista, permitidas)
            with self.assertRaisesRegex(UserError, 'no está permitida'):
                self.lead.pricelist_id = lista
            with self.assertRaisesRegex(UserError, 'no está permitida'):
                self.env['crm.lead'].create({'name': 'No permitido', 'pricelist_id': lista.id})
        self.assertIn(self.lista_a, permitidas)
        self.assertIn(self.lista_b, permitidas)
        self.assertIn(self.lead._incomel_lista_predeterminada(), permitidas)

    def test_contacto_con_lista_prohibida_no_la_asigna(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente P19',
                                                  'property_product_pricelist': self.prohibida.id})
        lead = self.env['crm.lead'].create({'name': 'Cliente con predeterminado', 'partner_id': cliente.id})
        self.assertFalse(lead.pricelist_id)
        with self.assertRaisesRegex(UserError, 'Seleccione la lista de precios'):
            self.env['crm.lead.line'].create({'lead_id': lead.id, 'product_id': self.producto.id})
        lead.pricelist_id = self.lista_b
        self.assertEqual(lead.pricelist_id, self.lista_b)

    def test_no_usa_resultados_de_una_lista_anterior(self):
        wiz = self.env['crm.lead.disponibilidad.wizard'].create({'lead_id': self.lead.id,
                                                               'product_id': self.producto.id})
        respuesta = {'price': 100.0, 'ubicaciones': [{'almacen_codigo': self.wh.code,
                     'almacen_nombre': self.wh.name, 'disponible': 2.0, 'precio': 100.0}]}
        with patch(ADAPTADOR, return_value=respuesta):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_ids.action_seleccionar_almacen()
        self.lead.pricelist_id = self.lista_b
        with self.assertRaisesRegex(UserError, 'lista de precios cambió'):
            wiz.action_agregar_linea()
        self.assertFalse(self.lead.line_ids)
