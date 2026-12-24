from unittest.mock import patch

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.conexion_incomel.models.xmlrpc_client import ConexionRemota

DESCARGAR = 'odoo.addons.conexion_incomel.models.xmlrpc_client.ConexionRemota.descargar'
AUTENTICAR = 'odoo.addons.conexion_incomel.models.xmlrpc_client.ConexionRemota.autenticar'
IDIOMAS = 'odoo.addons.conexion_incomel.models.xmlrpc_client.ConexionRemota.idiomas_activos'
EJECUTAR = 'odoo.addons.conexion_incomel.models.xmlrpc_client.ConexionRemota.execute'


@tagged('post_install', '-at_install')
class TestP10ProductoCompleto(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conexion = cls.env['conexion.incomel.conexion'].create({
            'name': 'Incomel', 'url': 'https://x.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'SECRETO-123'})
        cls.remoto = {
            'id': 9, 'barcode': '252004384', 'default_code': '252004384',
            'product_tmpl_id': [5, 'CLOSET INTAP'],
            'name': 'CLOSET INTAP ENTRETENIMIENTO ARMADO', 'list_price': 3039.0,
            'categ_id': [3, 'ELECTRODOMESTICOS / MUEBLES / DORMITORIO / CLOSET'],
            'uom_id': [1, 'Unidades'], 'detailed_type': 'product', 'sale_ok': False,
            '__incomel__': {'incomel_modelo': 'ENTRETENIMIENTO WENGUE', 'incomel_marca': 'INTAP',
                            'incomel_generico': 'CLOSET', 'incomel_garantia': False,
                            'incomel_color': False, 'incomel_sale_warehouse': False}}

    def _importar(self, codigo='252004384'):
        imp = self.env['conexion.incomel.importador']
        with patch(AUTENTICAR), patch(IDIOMAS, return_value=[]), \
                patch(DESCARGAR, return_value=[dict(self.remoto)]), \
                patch(EJECUTAR, return_value=[{'image_1920': False}]):
            return imp.importar_producto(self.conexion, codigo)

    def test_crea_con_todos_los_campos(self):
        prod, _avisos = self._importar()
        self.assertEqual(prod.name, 'CLOSET INTAP ENTRETENIMIENTO ARMADO')
        self.assertEqual(prod.list_price, 3039.0)
        self.assertEqual(prod.categ_id.complete_name,
                         'ELECTRODOMESTICOS / MUEBLES / DORMITORIO / CLOSET')
        self.assertEqual(prod.incomel_marca, 'INTAP')
        self.assertEqual(prod.incomel_modelo, 'ENTRETENIMIENTO WENGUE')
        self.assertEqual(prod.incomel_generico, 'CLOSET')
        self.assertEqual(prod.barcode, '252004384')
        self.assertEqual(prod.default_code, '252004384')
        self.assertTrue(prod.sale_ok)

    def test_completa_producto_local_incompleto(self):
        viejo = self.env['product.product'].create({
            'name': '252004384', 'barcode': '252004384', 'list_price': 1.0})
        prod, _avisos = self._importar()
        self.assertEqual(prod, viejo)
        self.assertEqual(viejo.name, 'CLOSET INTAP ENTRETENIMIENTO ARMADO')
        self.assertEqual(viejo.list_price, 3039.0)
        self.assertEqual(viejo.incomel_marca, 'INTAP')
        self.assertEqual(self.env['product.product'].search_count(
            [('barcode', '=', '252004384')]), 1)

    def test_producto_local_normal_no_llama_al_remoto(self):
        self.env['product.product'].create({'name': 'Propio', 'barcode': '555'})
        with patch(DESCARGAR) as mock:
            self.env['conexion.incomel.importador'].importar_producto(self.conexion, '555')
        mock.assert_not_called()

    def test_variante_se_completa_con_su_plantilla(self):
        remoto = ConexionRemota('https://x.test', 'db', 'u', 'k')
        remoto.uid = 1

        def fake(model, method, *args, **kw):
            if method == 'fields_get':
                return {'barcode': {'type': 'char', 'store': True, 'string': 'Barcode'},
                        'name': {'type': 'char', 'store': False, 'string': 'Name'},
                        'product_tmpl_id': {'type': 'many2one', 'store': True, 'string': 'T'}} \
                    if model == 'product.product' else \
                    {'name': {'type': 'char', 'store': True, 'string': 'Name'},
                     'list_price': {'type': 'float', 'store': True, 'string': 'Price'}}
            if model == 'product.product':
                return [{'id': 9, 'barcode': 'B', 'product_tmpl_id': [5, 'X']}]
            return [{'id': 5, 'name': 'Nombre ES', 'list_price': 10.0}]
        with patch.object(ConexionRemota, 'execute', side_effect=fake):
            filas = remoto.descargar('product.product', [('barcode', '=', 'B')], lang='es_GT')
        self.assertEqual(filas[0]['name'], 'Nombre ES')
        self.assertEqual(filas[0]['list_price'], 10.0)
        self.assertEqual(filas[0]['id'], 9)
