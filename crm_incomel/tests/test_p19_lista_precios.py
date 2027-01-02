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
                                                  'specific_property_product_pricelist': self.prohibida.id})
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

    def test_comparacion_muestra_nombres_y_no_modifica_contacto(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente P20 comparación',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        datos = self.env['crm.lead'].incomel_comparar_listas_contacto(
            cliente.id, self.env.company.id, self.lista_b.id)
        self.assertTrue(datos['diferentes'])
        self.assertTrue(datos['actual_permitida'])
        self.assertEqual(datos['actual']['display_name'], self.lista_a.display_name)
        self.assertEqual(datos['seleccionada']['display_name'], self.lista_b.display_name)
        self.assertEqual(cliente.property_product_pricelist, self.lista_a)
        iguales = self.env['crm.lead'].incomel_comparar_listas_contacto(
            cliente.id, self.env.company.id, self.lista_a.id)
        self.assertFalse(iguales['diferentes'])

    def test_confirmacion_actualiza_contacto_al_guardar(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente P20 guardar',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad P20', 'partner_id': cliente.id})
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        # La consulta del diálogo no toca el contacto antes de guardar.
        self.assertEqual(cliente.property_product_pricelist, self.lista_a)
        lead.write({'pricelist_id': self.lista_b.id,
                    'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertEqual(lead.pricelist_id, self.lista_b)
        self.assertEqual(cliente.property_product_pricelist, self.lista_b)
        self.assertFalse(lead.incomel_confirmacion_lista)

    def test_confirmacion_en_oportunidad_nueva_con_lista_prohibida(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente P20 predeterminado',
                                                  'specific_property_product_pricelist': self.prohibida.id})
        Lead = self.env['crm.lead']
        datos = Lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        self.assertFalse(datos['actual_permitida'])
        lead = Lead.create({'name': 'Oportunidad P20 nueva', 'partner_id': cliente.id,
                            'pricelist_id': self.lista_b.id,
                            'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertEqual(lead.pricelist_id, self.lista_b)
        self.assertEqual(cliente.property_product_pricelist, self.lista_b)
        self.assertFalse(lead.incomel_confirmacion_lista)

    def test_confirmacion_no_sobrescribe_cambio_posterior_del_contacto(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente P20 concurrencia',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad P20', 'partner_id': cliente.id})
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        cliente.specific_property_product_pricelist = self.prohibida
        with self.assertRaisesRegex(UserError, 'cambió'):
            lead.write({'pricelist_id': self.lista_b.id,
                        'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertEqual(cliente.property_product_pricelist, self.prohibida)
        self.assertEqual(lead.pricelist_id, self.lista_a)

    def test_confirmacion_bloqueada_si_ya_tiene_lineas(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente P20 líneas',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad P20', 'partner_id': cliente.id})
        self.env['crm.lead.line'].create({'lead_id': lead.id, 'product_id': self.producto.id})
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        with self.assertRaisesRegex(UserError, 'sin líneas'):
            lead.write({'pricelist_id': self.lista_b.id,
                        'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertEqual(cliente.property_product_pricelist, self.lista_a)

    def test_sin_lista_especifica_conserva_y_asigna_lista_oportunidad(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente sin lista P20',
                                                  'specific_property_product_pricelist': False})
        self.assertFalse(cliente.specific_property_product_pricelist)
        self.lead.write({'partner_id': cliente.id})
        self.assertEqual(self.lead.pricelist_id, self.lista_a)
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_a)

    def test_cambio_manual_sin_lineas_actualiza_contacto(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente cambio P20',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad cambio', 'partner_id': cliente.id})
        lead.pricelist_id = self.lista_b
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_b)
        self.env['crm.lead.line'].create({'lead_id': lead.id, 'product_id': self.producto.id})
        with self.assertRaises(UserError):
            lead.pricelist_id = self.lista_a
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_b)

    def test_comparacion_distingue_tarifa_heredada(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente tarifa heredada P20',
                                                  'specific_property_product_pricelist': False})
        datos = self.env['crm.lead'].incomel_comparar_listas_contacto(
            cliente.id, self.env.company.id, self.lista_b.id)
        self.assertFalse(datos['actual'])
        self.assertFalse(datos['actual_permitida'])
        self.assertFalse(cliente.specific_property_product_pricelist)

    def test_contacto_sin_tarifa_asignada_al_crear_con_lista(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente nuevo P20',
                                                  'specific_property_product_pricelist': False})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad nueva', 'partner_id': cliente.id,
                                             'pricelist_id': self.lista_b.id})
        self.assertEqual(lead.pricelist_id, self.lista_b)
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_b)

    def test_elegir_lista_contacto_no_cambia_su_tarifa(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente conserva P20',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad conserva', 'partner_id': cliente.id})
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        lead.write({'pricelist_id': datos['actual']['id']})
        self.assertEqual(lead.pricelist_id, self.lista_a)
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_a)

    def test_confirmacion_write_vacio_no_bloquea(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente confirmación vacía',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        Lead = self.env['crm.lead']
        datos = Lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        self.assertTrue(Lead.write({'incomel_confirmacion_lista': datos['confirmacion']}))
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_a)

    def test_reenvio_confirmacion_ya_aplicada_con_lineas(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente reenvío',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad reenvío', 'partner_id': cliente.id})
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        lead.write({'pricelist_id': self.lista_b.id, 'incomel_confirmacion_lista': datos['confirmacion']})
        self.env['crm.lead.line'].create({'lead_id': lead.id, 'product_id': self.producto.id})
        lead.write({'name': 'Edición posterior', 'pricelist_id': self.lista_b.id,
                    'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertEqual(lead.pricelist_id, self.lista_b)
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_b)
        self.assertEqual(len(lead.line_ids), 1)

    def test_borrar_todas_las_lineas_y_cambiar_lista_en_el_mismo_guardado(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente elimina líneas',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad elimina líneas', 'partner_id': cliente.id})
        lineas = self.env['crm.lead.line'].create([
            {'lead_id': lead.id, 'product_id': self.producto.id},
            {'lead_id': lead.id, 'product_id': self.producto.id},
        ])
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        with self.assertRaisesRegex(UserError, 'sin líneas'):
            lead.write({'line_ids': [(2, lineas[0].id, 0)], 'pricelist_id': self.lista_b.id,
                        'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertEqual(len(lead.line_ids), 2)
        lead.write({'line_ids': [(2, linea.id, 0) for linea in lineas], 'pricelist_id': self.lista_b.id,
                    'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertFalse(lead.line_ids)
        self.assertEqual(lead.pricelist_id, self.lista_b)
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_b)

    def test_no_actualiza_contacto_con_confirmacion_reenviada_si_cambio_su_lista(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente tarifa modificada',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad tarifa modificada', 'partner_id': cliente.id})
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        lead.write({'pricelist_id': self.lista_b.id, 'incomel_confirmacion_lista': datos['confirmacion']})
        self.env['crm.lead.line'].create({'lead_id': lead.id, 'product_id': self.producto.id})
        cliente.specific_property_product_pricelist = self.lista_a
        with self.assertRaisesRegex(UserError, 'sin líneas'):
            lead.write({'incomel_confirmacion_lista': datos['confirmacion']})
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_a)

    def test_guardado_formulario_borrador_sin_productos(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente formulario sin líneas',
                                                  'specific_property_product_pricelist': self.lista_a.id})
        lead = self.env['crm.lead'].create({'name': 'Oportunidad formulario', 'partner_id': cliente.id,
                                            'type': 'opportunity', 'almacen_id': self.wh.id})
        datos = lead.incomel_comparar_listas_contacto(cliente.id, self.env.company.id, self.lista_b.id)
        resultado = lead.web_save({'pricelist_id': self.lista_b.id,
                                   'incomel_confirmacion_lista': datos['confirmacion'], 'line_ids': []},
                                  {'pricelist_id': {}, 'incomel_confirmacion_lista': {}, 'line_ids': {}})
        self.assertEqual(resultado[0]['pricelist_id'], self.lista_b.id)
        self.assertFalse(resultado[0]['incomel_confirmacion_lista'])
        self.assertFalse(lead.line_ids)
        self.assertEqual(cliente.specific_property_product_pricelist, self.lista_b)
