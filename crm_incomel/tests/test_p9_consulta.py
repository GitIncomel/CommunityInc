from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.conexion_incomel.models.xmlrpc_client import ConexionRemota

DESCARGAR = ('odoo.addons.conexion_incomel.models.xmlrpc_client.ConexionRemota.descargar')
AUTENTICAR = ('odoo.addons.conexion_incomel.models.xmlrpc_client.ConexionRemota.autenticar')
IDIOMAS = ('odoo.addons.conexion_incomel.models.xmlrpc_client.ConexionRemota.idiomas_activos')
ADAPTADOR = 'odoo.addons.crm_incomel.models.crm_lead.CrmLead._incomel_get_precio_ubicaciones'


@tagged('post_install', '-at_install')
class TestP9Consulta(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conexion = cls.env['conexion.incomel.conexion'].create({
            'name': 'Incomel', 'url': 'https://x.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'SECRETO-123'})
        cls.pricelist = cls.env['product.pricelist'].create({'name': 'Tarifa P9'})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Oportunidad P9', 'type': 'opportunity', 'pricelist_id': cls.pricelist.id,
            'almacen_id': cls.env['stock.warehouse'].search([], limit=1).id})
        params = cls.env['ir.config_parameter'].sudo()
        params.set_param('crm_incomel.activar_conexion', 'True')
        params.set_param('crm_incomel.conexion_id', str(cls.conexion.id))
        cls.remoto = {'id': 9, 'name': 'Moto P9', 'barcode': '7509999999999',
                      'default_code': 'P9', 'list_price': 100.0, 'detailed_type': 'product',
                      'product_tmpl_id': [5, 'Moto P9'],
                      '__incomel__': {'incomel_marca': 'KAYO'}}

    def _wizard(self, codigo):
        return self.env['crm.lead.disponibilidad.wizard'].create({
            'lead_id': self.lead.id, 'modo': 'consulta', 'codigo_consulta': codigo})

    def test_p11_faltan_campos(self):
        wiz = self._wizard('')
        self.lead.almacen_id = False
        with self.assertRaises(UserError) as cm:
            wiz.action_buscar_producto()
        self.assertIn('Almacén', str(cm.exception))
        self.assertIn('Código de barras', str(cm.exception))

    def test_p11_modo_por_defecto_consulta(self):
        wiz = self.env['crm.lead.disponibilidad.wizard'].create({'lead_id': self.lead.id})
        self.assertEqual(wiz.modo, 'consulta')

    def test_crea_producto_y_consulta_disponibilidad(self):
        wiz = self._wizard('7509999999999')
        respuesta = {'price': 10.0, 'ubicaciones': [
            {'almacen_codigo': 'X', 'almacen_nombre': 'X', 'disponible': 1.0}]}
        with patch(AUTENTICAR), patch(IDIOMAS, return_value=[]), \
                patch(DESCARGAR, return_value=[dict(self.remoto)]), \
                patch(ADAPTADOR, return_value=respuesta):
            wiz.action_buscar_producto()
        prod = self.env['product.product'].search([('barcode', '=', '7509999999999')])
        self.assertEqual(len(prod), 1)
        self.assertEqual(prod.incomel_marca, 'KAYO')
        self.assertEqual(wiz.product_id, prod)
        self.assertEqual(wiz.modo, 'consulta')
        self.assertTrue(wiz.consultado)

    def test_reutiliza_producto_local_sin_llamar_al_remoto(self):
        prod = self.env['product.product'].create({'name': 'Local', 'barcode': '123456'})
        wiz = self._wizard('123456')
        with patch(DESCARGAR) as mock, patch(ADAPTADOR, return_value={'price': 1, 'ubicaciones': [
                {'almacen_codigo': 'X', 'disponible': 1.0}]}):
            wiz.action_buscar_producto()
        mock.assert_not_called()
        self.assertEqual(wiz.product_id, prod)

    def test_no_duplica_si_ya_existe_por_referencia(self):
        prod = self.env['product.product'].create({'name': 'Local', 'default_code': 'P9'})
        wiz = self._wizard('7509999999999')
        with patch(AUTENTICAR), patch(IDIOMAS, return_value=[]), \
                patch(DESCARGAR, return_value=[dict(self.remoto)]), \
                patch(ADAPTADOR, return_value={'price': 1, 'ubicaciones': [
                    {'almacen_codigo': 'X', 'disponible': 1.0}]}):
            wiz.action_buscar_producto()
        self.assertEqual(wiz.product_id, prod)
        self.assertEqual(self.env['product.product'].search_count(
            [('default_code', '=', 'P9')]), 1)

    def test_no_encontrado(self):
        wiz = self._wizard('000')
        with patch(AUTENTICAR), patch(IDIOMAS, return_value=[]), \
                patch(DESCARGAR, return_value=[]):
            with self.assertRaisesRegex(UserError, 'No se encontró'):
                wiz.action_buscar_producto()

    def test_conexion_falla(self):
        wiz = self._wizard('000')
        with patch(AUTENTICAR, side_effect=OSError('sin red')):
            with self.assertRaisesRegex(UserError, 'No se pudo consultar Incomel'):
                wiz.action_buscar_producto()

    def test_sin_conexion_configurada(self):
        self.env['ir.config_parameter'].sudo().set_param('crm_incomel.activar_conexion', '')
        wiz = self._wizard('000')
        with self.assertRaises(UserError):
            wiz.action_buscar_producto()

    def test_codigo_vacio(self):
        wiz = self._wizard('   ')
        with self.assertRaises(UserError):
            wiz.action_buscar_producto()
