from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

ADAPTADOR = 'odoo.addons.crm_incomel.models.crm_lead.CrmLead._incomel_get_precio_ubicaciones'


@tagged('post_install', '-at_install')
class TestP14(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Wh = cls.env['stock.warehouse']
        cls.wh1 = Wh.search([], limit=1)
        cls.wh2 = Wh.create({'name': 'Almacén P14', 'code': 'P14'})
        cls.producto = cls.env['product.product'].create(
            {'name': 'Moto P14', 'sale_ok': True, 'barcode': 'P14-0001'})
        cls.lista = cls.env['product.pricelist'].create({'name': 'Lista P14'})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Cliente P14', 'property_product_pricelist': cls.lista.id})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Op P14', 'type': 'opportunity', 'partner_id': cls.partner.id,
            'almacen_id': cls.wh1.id})

    def _wizard(self, almacen=None):
        if almacen and self.lead.almacen_id != almacen:
            self.lead.almacen_id = almacen
        return self.env['crm.lead.disponibilidad.wizard'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id, 'quantity': 1.0})

    def _resp(self, chasis1, chasis2=None):
        return {'price': 10.0, 'ubicaciones': [
            {'almacen_codigo': self.wh2.code, 'almacen_nombre': self.wh2.name,
             'disponible': 3.0, 'precio': 10.0, 'chasis': ', '.join(chasis2 or []),
             'chasis_lista': chasis2 or []},
            {'almacen_codigo': self.wh1.code, 'almacen_nombre': self.wh1.name,
             'disponible': 2.0, 'precio': 10.0, 'chasis': ', '.join(chasis1),
             'chasis_lista': chasis1}]}

    # --- 1. Lista de precios
    def test_lista_de_precios_solo_lectura_con_lineas_en_la_vista(self):
        arch = self.env.ref('crm_incomel.crm_lead_view_form_incomel').arch_db
        self.assertRegex(arch, r'<field name="pricelist_id"[^>]*readonly="remote_order_id or line_ids or estado_venta ==')

    def test_lista_de_precios_sale_del_contacto(self):
        self.assertEqual(self.lead.pricelist_id, self.lista)

    def test_lista_de_precios_sin_contacto_usa_la_de_la_compania(self):
        lead = self.env['crm.lead'].create({'name': 'Sin contacto P14', 'type': 'opportunity'})
        self.assertEqual(lead.pricelist_id, lead._incomel_lista_predeterminada())

    # --- 2. Chasis
    def test_varios_chasis_se_muestran_en_filas_independientes(self):
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self._resp(['A1', 'A2'])):
            wiz.action_consultar_disponibilidad()
        filas = wiz.resultado_ids.filtered(lambda r: r.warehouse_id == self.wh1)
        self.assertEqual(filas.mapped('chasis'), ['A1', 'A2'])
        self.assertEqual(filas.mapped('disponible'), [1.0, 1.0])
        self.assertFalse(wiz.resultado_elegido_id)
        with self.assertRaisesRegex(UserError, 'elija el almacén'):
            wiz.action_agregar_linea()
        filas[1].action_seleccionar_almacen()
        wiz.action_agregar_linea()
        self.assertEqual(self.lead.line_ids.chasis, 'A2')

    def test_un_solo_chasis_se_elige_al_pulsar_fila(self):
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self._resp(['SOLO'])):
            wiz.action_consultar_disponibilidad()
        self.assertFalse(wiz.chasis_elegido_id)
        wiz.resultado_ids.filtered(lambda r: r.chasis == 'SOLO').action_seleccionar_almacen()
        self.assertEqual(wiz.chasis_elegido_id.name, 'SOLO')
        wiz.action_agregar_linea()
        self.assertEqual(self.lead.line_ids.chasis, 'SOLO')

    def test_chasis_de_otra_ubicacion_no_vale(self):
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self._resp(['A1', 'A2'], ['B1', 'B2'])):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_ids.filtered(lambda r: r.chasis == 'A1').action_seleccionar_almacen()
        wiz.chasis_elegido_id = wiz.resultado_ids.filtered(lambda r: r.chasis == 'B1').chasis_ids
        with self.assertRaisesRegex(UserError, 'Seleccione nuevamente la fila'):
            wiz.action_agregar_linea()

    # --- 3. Almacén solo como referencia
    def test_se_muestran_todas_las_ubicaciones_y_la_de_referencia_primero(self):
        wiz = self._wizard(self.wh1)
        with patch(ADAPTADOR, return_value=self._resp(['A1'], ['B1'])):
            wiz.action_consultar_disponibilidad()
        self.assertEqual(len(wiz.resultado_ids), 2)
        self.assertEqual(wiz.resultado_ids[0].warehouse_id, self.wh1)
        self.assertTrue(wiz.resultado_ids[0].es_referencia)
        self.assertFalse(wiz.resultado_elegido_id)

    def test_linea_de_otro_almacen_ya_no_se_rechaza(self):
        # p18: se quitó el almacén fijo; se pueden mezclar almacenes en la oportunidad.
        self.env['crm.lead.line'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id,
            'warehouse_id': self.wh1.id})
        wiz = self._wizard(self.wh1)
        with patch(ADAPTADOR, return_value=self._resp(['A1'], ['B1'])):
            wiz.action_consultar_disponibilidad()
        fila = wiz.resultado_ids.filtered(lambda r: r.warehouse_id == self.wh2)
        accion = fila.action_seleccionar_almacen()
        self.assertEqual(accion['res_id'], wiz.id)
        self.assertTrue(fila.seleccionado)
        self.assertEqual(wiz.resultado_ids.filtered('seleccionado'), fila)
        self.assertEqual(wiz.chasis_elegido_id.name, 'B1')
        self.assertEqual(wiz.almacen_id, self.wh1)
        wiz.action_agregar_linea()
        self.assertEqual(self.lead.line_ids.mapped('warehouse_id'), self.wh1 | self.wh2)

    def test_seleccionar_fila_reinicia_chasis_y_mantiene_cantidad_unitaria(self):
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self._resp(['A1'], ['B1', 'B2'])):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_ids.filtered(lambda r: r.chasis == 'A1').action_seleccionar_almacen()
        self.assertEqual(wiz.chasis_elegido_id.name, 'A1')
        fila = wiz.resultado_ids.filtered(lambda r: r.chasis == 'B2')
        fila.action_seleccionar_almacen()
        self.assertEqual(wiz.resultado_elegido_id, fila)
        self.assertEqual(wiz.chasis_elegido_id.name, 'B2')
        self.assertEqual(wiz.quantity, 1.0)
        wiz.action_agregar_linea()
        self.assertEqual(self.lead.line_ids.warehouse_id, self.wh2)
        self.assertEqual(self.lead.line_ids.chasis, 'B2')
        self.assertEqual(self.lead.almacen_id, self.wh1)

    def test_cantidad_se_limita_al_stock_de_la_fila(self):
        wiz = self._wizard()
        resp = self._resp([])
        with patch(ADAPTADOR, return_value=resp):
            wiz.action_consultar_disponibilidad()
        fila = wiz.resultado_ids.filtered(lambda r: r.warehouse_id == self.wh1)
        wiz.quantity = 9
        fila.action_seleccionar_almacen()
        self.assertEqual(wiz.quantity, 2.0)
        wiz.quantity = 8
        self.assertIn('warning', wiz._onchange_quantity())
        self.assertEqual(wiz.quantity, 2.0)
        self.assertEqual(wiz.resultado_elegido_id, fila)
        wiz.quantity = 3
        with self.assertRaisesRegex(UserError, 'no puede superar'):
            wiz.action_agregar_linea()
        wiz.quantity = 0
        with self.assertRaisesRegex(UserError, 'mayor que cero'):
            wiz.action_agregar_linea()
        wiz.quantity = 2
        with patch(ADAPTADOR, return_value=resp) as mock:
            wiz.action_agregar_linea()
        mock.assert_called_once_with(wiz.pricelist_id, self.producto.barcode, 2, self.wh1.code)
        self.assertEqual(self.lead.line_ids.product_uom_qty, 2.0)

    def test_cambio_cantidad_revalida_disponibilidad(self):
        wiz = self._wizard()
        resp = self._resp([])
        with patch(ADAPTADOR, return_value=resp):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_ids.filtered(lambda r: r.warehouse_id == self.wh1).action_seleccionar_almacen()
        wiz.quantity = 2
        with patch(ADAPTADOR, return_value={'price': 10, 'ubicaciones': []}):
            with self.assertRaisesRegex(UserError, 'ya no tiene disponibilidad'):
                wiz.action_agregar_linea()
        self.assertFalse(self.lead.line_ids)

    def test_vista_sin_cantidad_chasis_y_boton_condicionado(self):
        arch = self.env.ref('crm_incomel.crm_lead_disponibilidad_wizard_form').arch_db
        self.assertNotIn('name="chasis_cantidad"', arch)
        self.assertIn('invisible="not consultado or not resultado_elegido_id"', arch)
        self.assertIn('name="chasis_elegido_id" invisible="1"', arch)

    def test_vistas_no_abren_fichas_relacionadas(self):
        from ast import literal_eval
        from lxml import etree

        vista = etree.fromstring(self.env.ref(
            'crm_incomel.crm_lead_view_form_incomel').arch_db.encode())
        for nombre in ('pricelist_id', 'almacen_id', 'product_id', 'warehouse_id'):
            campos = vista.xpath("//field[@name='%s']" % nombre)
            self.assertTrue(campos)
            for campo in campos:
                self.assertTrue(literal_eval(campo.get('options'))['no_open'])
        contactos = vista.xpath("//xpath[contains(@expr, 'partner_id')]/attribute[@name='options']")
        self.assertEqual(len(contactos), 2)
        for opciones in contactos:
            self.assertTrue(literal_eval(opciones.text)['no_open'])
        asistente = etree.fromstring(self.env.ref(
            'crm_incomel.crm_lead_disponibilidad_wizard_form').arch_db.encode())
        for nombre in ('pricelist_id', 'almacen_id', 'product_id', 'warehouse_id'):
            campo = asistente.xpath("//field[@name='%s']" % nombre)[0]
            self.assertTrue(literal_eval(campo.get('options'))['no_open'])
        resultados = asistente.xpath("//field[@name='resultado_ids']")[0]
        self.assertEqual(resultados.get('widget'), 'incomel_disponibilidad_seleccion')
        self.assertTrue(resultados.xpath(".//button[@class='o_incomel_seleccionar_fila']"))
