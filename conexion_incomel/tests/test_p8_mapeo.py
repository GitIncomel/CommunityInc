import json
import base64
from unittest.mock import MagicMock, patch

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.conexion_incomel.models import mapeo
from odoo.addons.conexion_incomel.models.xmlrpc_client import ConexionRemota


@tagged('post_install', '-at_install')
class TestP8Mapeo(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    def test_normalizar_y_resolver_por_etiqueta(self):
        self.assertEqual(mapeo.normalizar('Género '), 'GENERO')
        campos = {'x_studio_cualquiera': {'type': 'char', 'string': 'Garantía'},
                  'color': {'type': 'integer', 'string': 'Color Index'}}
        self.assertEqual(mapeo.resolver_campo(campos, '', (), ('GARANTIA',), ('char',)),
                         'x_studio_cualquiera')
        self.assertEqual(mapeo.resolver_campo(campos, 'color', (), ('X',), ('char',)), 'color')
        self.assertEqual(mapeo.resolver_campo(campos, '', (), ('COLOR',), ('char',)), '')

    def test_convertir_valor(self):
        self.assertEqual(mapeo.convertir_valor([3, 'KAYO'], {'type': 'many2one'}), 'KAYO')
        self.assertEqual(mapeo.convertir_valor('m', {'type': 'selection', 'selection': [['m', 'Masculino']]}),
                         'Masculino')
        self.assertFalse(mapeo.convertir_valor(False, {'type': 'char'}))
        self.assertFalse(mapeo.convertir_valor(None, {'type': 'boolean'}))

    def test_elegir_idioma(self):
        self.assertEqual(mapeo.elegir_idioma(['en_US', 'es_ES'], 'es_GT', ['es_ES']), 'es_ES')
        self.assertEqual(mapeo.elegir_idioma([], 'es_GT', ['es_ES']), 'es_GT')
        self.assertEqual(mapeo.elegir_idioma(['en_US'], 'es_GT', ['es_ES']), '')

    def test_descargar_pasa_idioma_y_mapea(self):
        llamadas = []
        remoto = ConexionRemota('https://x.test', 'db', 'u', 'k')
        remoto.uid = 1

        def ejecutar(model, method, *args, **kw):
            llamadas.append((model, method, kw.get('context')))
            if method == 'fields_get':
                return {'name': {'type': 'char', 'store': True, 'string': 'Nombre'},
                        'x_studio_marca': {'type': 'char', 'store': True, 'string': 'Marca'}}
            return [{'id': 1, 'name': 'A', 'x_studio_marca': 'KAYO'}]
        remoto.execute = ejecutar
        filas = remoto.descargar('product.template', [], lang='es_GT')
        self.assertTrue(all(c[2] == {'lang': 'es_GT'} for c in llamadas))
        self.assertEqual(filas[0][mapeo.CLAVE_MAPEADO]['incomel_marca'], 'KAYO')

    def test_cargar_producto_con_campos_incomel(self):
        conexion = self.env['conexion.incomel.conexion'].create(
            {'name': 'c', 'url': 'https://x.test', 'db_name': 'd', 'username': 'u', 'api_key': 'k'})
        modelo = self.env['ir.model']._get('product.template')
        desc = self.env['conexion.incomel.descarga'].create(
            {'name': 'p', 'conexion_id': conexion.id, 'model_id': modelo.id})
        reg = {'name': 'CONSIGNA KAYO', 'default_code': 'P8-001',
               mapeo.CLAVE_MAPEADO: {'incomel_modelo': 'A 110 PRO', 'incomel_marca': 'KAYO',
                                     'incomel_color': False}}
        desc.write({'resultado': base64.b64encode(json.dumps([reg]).encode()), 'state': 'obtenido'})
        desc._cargar()
        prod = self.env['product.template'].search([('default_code', '=', 'P8-001')])
        self.assertEqual(prod.incomel_modelo, 'A 110 PRO')
        self.assertEqual(prod.incomel_marca, 'KAYO')

    def test_cargar_contacto_con_lista_de_precios_nueva(self):
        conexion = self.env['conexion.incomel.conexion'].create(
            {'name': 'c', 'url': 'https://x.test', 'db_name': 'd', 'username': 'u', 'api_key': 'k'})
        modelo = self.env['ir.model']._get('res.partner')
        desc = self.env['conexion.incomel.descarga'].create(
            {'name': 'c', 'conexion_id': conexion.id, 'model_id': modelo.id})
        reg = {'name': 'ABASTECEDORA TEXTIL, S.A', 'vat': '34037322',
               mapeo.CLAVE_MAPEADO: {'incomel_dpi': '123', 'incomel_fecha_nacimiento': '1990-05-01',
                                     'property_product_pricelist': 'LISTA P8 NUEVA'}}
        desc.write({'resultado': base64.b64encode(json.dumps([reg]).encode()), 'state': 'obtenido'})
        desc._cargar()
        partner = self.env['res.partner'].search([('vat', '=', '34037322')])
        self.assertEqual(partner.incomel_dpi, '123')
        self.assertEqual(str(partner.incomel_fecha_nacimiento), '1990-05-01')
        self.assertEqual(partner.property_product_pricelist.name, 'LISTA P8 NUEVA')
