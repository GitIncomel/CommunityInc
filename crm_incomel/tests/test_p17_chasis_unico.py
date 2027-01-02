from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase

from .test_crm_incomel import PROXY, _factory
from .test_p14_correcciones import ADAPTADOR
from .test_p16_chasis_duplicar import FakeRemotoChasis


class TestChasisUnico(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].create({'name': 'Bodega P17', 'code': 'W17'})
        cls.producto = cls.env['product.product'].create({
            'name': 'Moto P17', 'sale_ok': True, 'barcode': 'P17-0001', 'default_code': 'P17'})
        cls.partner = cls.env['res.partner'].create({'name': 'Cliente P17', 'vat': 'BE0477472701'})
        cls.pricelist = cls.env['product.pricelist'].create({'name': 'Tarifa P17'})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Op P17', 'type': 'opportunity', 'partner_id': cls.partner.id,
            'pricelist_id': cls.pricelist.id, 'almacen_id': cls.wh.id})

    def _linea(self, chasis, qty=1.0):
        return self.env['crm.lead.line'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id,
            'warehouse_id': self.wh.id, 'chasis': chasis, 'product_uom_qty': qty})

    def _wizard(self, qty=1.0):
        return self.env['crm.lead.disponibilidad.wizard'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id, 'quantity': qty})

    def _resp(self, chasis):
        return {'price': 10.0, 'ubicaciones': [
            {'almacen_codigo': self.wh.code, 'almacen_nombre': self.wh.name,
             'disponible': 2.0, 'precio': 10.0, 'chasis': ', '.join(chasis),
             'chasis_lista': chasis}]}

    # --- una unidad por línea con chasis
    def test_linea_con_chasis_cantidad_mayor_a_uno_se_rechaza(self):
        with self.assertRaisesRegex(ValidationError, 'de uno en uno'):
            self._linea('AA1', qty=2)

    def test_linea_sin_chasis_admite_cualquier_cantidad(self):
        self.assertEqual(self._linea(False, qty=5).product_uom_qty, 5)

    def test_asistente_con_chasis_y_cantidad_dos_se_rechaza(self):
        wiz = self._wizard(qty=2)
        with patch(ADAPTADOR, return_value=self._resp(['A1', 'A2'])):
            wiz.action_consultar_disponibilidad()
        wiz.resultado_ids[0].action_seleccionar_almacen()
        self.assertEqual(wiz.quantity, 1.0)
        wiz.quantity = 2
        with self.assertRaisesRegex(UserError, 'de uno en uno'):
            wiz.action_agregar_linea()

    # --- sin chasis repetido en la oportunidad
    def test_chasis_repetido_en_la_oportunidad_se_rechaza(self):
        self._linea('MD2B44BX6TWM58037')
        with self.assertRaisesRegex(ValidationError, 'MD2B44BX6TWM58037'):
            self._linea(' md2b44bx6twm58037 ')

    def test_mismo_chasis_en_otra_oportunidad_se_permite(self):
        self._linea('ZZ9')
        otra = self.lead.copy()
        self.env['crm.lead.line'].create({
            'lead_id': otra.id, 'product_id': self.producto.id, 'chasis': 'ZZ9'})

    def test_asistente_excluye_chasis_ya_usados(self):
        self._linea('A1')
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self._resp(['A1', 'A2', 'A3'])):
            wiz.action_consultar_disponibilidad()
        self.assertEqual(wiz.resultado_ids.mapped('chasis'), ['A2', 'A3'])
        self.assertFalse(wiz.chasis_elegido_id)
        wiz.resultado_ids.filtered(lambda r: r.chasis == 'A2').action_seleccionar_almacen()
        wiz.action_agregar_linea()
        self.assertEqual(sorted(self.lead.line_ids.mapped('chasis')), ['A1', 'A2'])

    def test_asistente_no_preselecciona_el_unico_chasis_libre(self):
        self._linea('A1')
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self._resp(['A1', 'A2'])):
            wiz.action_consultar_disponibilidad()
        self.assertFalse(wiz.resultado_elegido_id)
        self.assertEqual(wiz.resultado_ids.chasis, 'A2')
        wiz.resultado_ids.action_seleccionar_almacen()
        self.assertEqual(wiz.chasis_elegido_id.name, 'A2')

    def test_asistente_todos_los_chasis_usados(self):
        self._linea('A1')
        wiz = self._wizard()
        with patch(ADAPTADOR, return_value=self._resp(['A1'])):
            wiz.action_consultar_disponibilidad()
        self.assertFalse(wiz.resultado_ids)
        self.assertFalse(wiz.consultado)
        self.assertIn('No se encontró disponibilidad', wiz.aviso)
        with self.assertRaises(UserError):
            wiz.action_agregar_linea()

    # --- nota de diagnóstico del chasis
    def _confirmar(self, remoto):
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()

    def _preparar_confirmacion(self):
        conexion = self.env['conexion.incomel.conexion'].create({
            'name': 'Incomel', 'url': 'https://x.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'SECRETO-123'})
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('crm_incomel.activar_conexion', 'True')
        params.set_param('crm_incomel.conexion_id', str(conexion.id))
        self._linea('CH-9')

    def _notas(self):
        return ' '.join(self.lead.message_ids.mapped('body'))

    def test_nota_de_diagnostico_con_lote_encontrado(self):
        self._preparar_confirmacion()
        self._confirmar(FakeRemotoChasis())
        notas = self._notas()
        self.assertIn('Diagnóstico de chasis', notas)
        self.assertIn('x_studio_chasis', notas)
        self.assertIn('stock.lot', notas)
        self.assertIn('lote de Incomel id 501', notas)

    def test_nota_de_diagnostico_lote_no_encontrado(self):
        self._preparar_confirmacion()
        self._confirmar(FakeRemotoChasis(lotes={}))
        self.assertIn('no se encontró el lote', self._notas())

    def test_nota_de_diagnostico_campo_vacio_tras_crear(self):
        self._preparar_confirmacion()
        self._confirmar(FakeRemotoChasis(guarda_chasis=False))
        self.assertIn('hubo que volver a escribirlo', self._notas())

    def test_nota_de_diagnostico_sin_campo_lista_candidatos(self):
        self._preparar_confirmacion()
        remoto = FakeRemotoChasis()
        remoto.campos_linea = {
            'product_uom_id': {'type': 'many2one'},
            'x_studio_numero_lote': {'type': 'many2one', 'string': 'Lote/Serie',
                                     'relation': 'stock.lot'}}
        self._confirmar(remoto)
        self.assertEqual(self.lead.estado_venta, 'confirmado')
        self.assertIn('x_studio_numero_lote', self._notas())
