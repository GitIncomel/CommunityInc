import json
import xmlrpc.client
from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

PROXY = 'odoo.addons.conexion_incomel.models.xmlrpc_client.xmlrpc.client.ServerProxy'


def _proxies(uid=7, search_read=None, fields=None, fail=None):
    common = MagicMock()
    obj = MagicMock()
    if fail:
        common.authenticate.side_effect = fail
    else:
        common.authenticate.return_value = uid

    def execute_kw(db, u, key, model, method, args, kwargs):
        if method == 'fields_get':
            return fields or {'name': {'type': 'char', 'store': True},
                              'image': {'type': 'binary', 'store': True},
                              'child_ids': {'type': 'one2many', 'store': True},
                              'calc': {'type': 'char', 'store': False}}
        return search_read if search_read is not None else []
    obj.execute_kw.side_effect = execute_kw

    def factory(url, **kw):
        return common if url.endswith('/common') else obj
    return factory, common, obj


class TestConexionIncomel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conexion = cls.env['conexion.incomel.conexion'].create({
            'url': 'https://x.example.com/', 'db_name': 'db',
            'username': 'u', 'api_key': 'k'})
        cls.descarga = cls.env['conexion.incomel.descarga'].create({
            'conexion_id': cls.conexion.id,
            'model_id': cls.env['ir.model']._get('res.partner.category').id,
            'domain': "[('name', 'ilike', 'a')]"})

    def test_defaults(self):
        self.assertEqual(self.conexion.state, 'borrador')
        self.assertEqual(self.descarga.state, 'borrador')

    def test_probar_conexion_exitosa(self):
        factory, common, _ = _proxies()
        with patch(PROXY, side_effect=factory):
            self.conexion.action_probar_conexion()
        self.assertEqual(self.conexion.state, 'exitoso')
        common.authenticate.assert_called_once_with('db', 'u', 'k', {})

    def test_probar_conexion_credenciales_malas(self):
        factory, _, _ = _proxies(uid=False)
        with patch(PROXY, side_effect=factory):
            self.conexion.action_probar_conexion()
        self.assertEqual(self.conexion.state, 'fallido')

    def test_probar_conexion_error_red(self):
        factory, _, _ = _proxies(fail=OSError('sin red'))
        with patch(PROXY, side_effect=factory):
            self.conexion.action_probar_conexion()
        self.assertEqual(self.conexion.state, 'fallido')

    def test_descargar_ok_sin_binarios(self):
        datos = [{'id': 1, 'name': 'Uno'}]
        factory, _, obj = _proxies(search_read=datos)
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()
        self.assertEqual(self.descarga.state, 'obtenido')
        self.assertEqual(json.loads(self.descarga.resultado), datos)
        self.assertTrue(self.descarga.fecha_descarga)
        llamada = [c for c in obj.execute_kw.call_args_list if c.args[4] == 'search_read'][0]
        self.assertEqual(llamada.args[6]['fields'], ['name'])
        self.assertEqual(llamada.args[5], [[('name', 'ilike', 'a')]])

    def test_descargar_falla(self):
        factory, _, _ = _proxies(fail=xmlrpc.client.Fault(1, 'Boom'))
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()
        self.assertEqual(self.descarga.state, 'fallida')
        self.assertIn('Boom', self.descarga.resultado)
        self.assertNotIn('api_key', self.descarga.resultado)

    def test_cargar_crea_registros(self):
        self.descarga.write({'state': 'obtenido', 'resultado': json.dumps(
            [{'id': 5, 'name': 'Etiqueta INCOMEL T11', 'color': 3}])})
        self.descarga.action_cargar()
        self.assertEqual(self.descarga.state, 'cargado')
        self.assertTrue(self.env['res.partner.category'].search(
            [('name', '=', 'Etiqueta INCOMEL T11')]))

    def test_cargar_solo_en_obtenido(self):
        with self.assertRaises(UserError):
            self.descarga.action_cargar()

    def test_cargar_json_invalido_no_cambia_estado(self):
        self.descarga.write({'state': 'obtenido', 'resultado': 'no es json'})
        with self.assertRaises(UserError):
            self.descarga.action_cargar()
        self.assertEqual(self.descarga.state, 'obtenido')
