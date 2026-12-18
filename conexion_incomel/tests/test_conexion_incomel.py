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
            'name': 'Conexión de prueba',
            'url': 'https://x.example.com/', 'db_name': 'db',
            'username': 'u', 'api_key': 'k'})
        cls.descarga = cls.env['conexion.incomel.descarga'].create({
            'name': 'Descarga de prueba',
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

    # ------------------------------------------------------------ versión 1.1
    def test_name_requerido(self):
        with self.assertRaises(Exception), self.cr.savepoint():
            self.env['conexion.incomel.conexion'].create({
                'url': 'https://x.example.com', 'db_name': 'db',
                'username': 'u', 'api_key': 'k'})
        with self.assertRaises(Exception), self.cr.savepoint():
            self.env['conexion.incomel.descarga'].create({
                'conexion_id': self.conexion.id})

    def test_name_es_rec_name(self):
        self.assertEqual(self.conexion.display_name, 'Conexión de prueba')
        self.assertEqual(self.descarga.display_name, 'Descarga de prueba')
        res = self.env['conexion.incomel.conexion'].name_search('de prueba')
        self.assertIn(self.conexion.id, [r[0] for r in res])

    def test_model_name_sigue_al_modelo(self):
        self.assertEqual(self.descarga.model_name, 'res.partner.category')
        self.descarga.model_id = self.env['ir.model']._get('res.country')
        self.assertEqual(self.descarga.model_name, 'res.country')

    def test_onchange_modelo_reinicia_dominio(self):
        self.descarga.model_id = self.env['ir.model']._get('res.country')
        self.descarga._onchange_model_id()
        self.assertEqual(self.descarga.domain, '[]')

    def test_recurrente_por_defecto_falso(self):
        self.assertFalse(self.descarga.descarga_recurrente)

    def test_cron_existe_apagado_diario(self):
        cron = self.env.ref('conexion_incomel.ir_cron_descarga_recurrente')
        self.assertFalse(cron.active)
        self.assertEqual((cron.interval_number, cron.interval_type), (1, 'days'))
        self.assertEqual(cron.model_id.model, 'conexion.incomel.descarga')

    def test_cron_solo_procesa_recurrentes(self):
        self.descarga.descarga_recurrente = True
        otra = self.descarga.copy({'name': 'No recurrente'})
        datos = [{'id': 1, 'name': 'Etiqueta CRON T11'}]
        factory, _, _ = _proxies(search_read=datos)
        with patch(PROXY, side_effect=factory):
            self.env['conexion.incomel.descarga']._cron_descarga_recurrente()
        self.assertEqual(self.descarga.state, 'cargado')
        self.assertEqual(otra.state, 'borrador')
        self.assertTrue(self.env['res.partner.category'].search(
            [('name', '=', 'Etiqueta CRON T11')]))

    def test_cron_un_fallo_no_detiene_a_los_demas(self):
        mala = self.descarga.copy({'name': 'Mala', 'descarga_recurrente': True})
        mala.conexion_id = self.env['conexion.incomel.conexion'].create({
            'name': 'Mala', 'url': 'https://mala.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'k'})
        self.descarga.descarga_recurrente = True
        datos = [{'id': 1, 'name': 'Etiqueta CRON T11 b'}]
        factory, common, obj = _proxies(search_read=datos)

        def fabrica(url, **kw):
            if 'mala.example.com' in url:
                raise OSError('sin red')
            return factory(url, **kw)
        with patch(PROXY, side_effect=fabrica):
            self.env['conexion.incomel.descarga']._cron_descarga_recurrente()
        self.assertEqual(mala.state, 'fallida')
        self.assertTrue(mala.resultado)
        self.assertEqual(self.descarga.state, 'cargado')

    def test_cron_falla_la_carga_deja_error_en_el_registro(self):
        self.descarga.descarga_recurrente = True
        factory, _, _ = _proxies(search_read=[{'id': 1, 'name': 'X'}])
        with patch(PROXY, side_effect=factory), patch.object(
                type(self.env['res.partner.category']), 'create',
                side_effect=ValueError('boom')):
            self.env['conexion.incomel.descarga']._cron_descarga_recurrente()
        self.assertEqual(self.descarga.state, 'fallida')
        self.assertIn('boom', self.descarga.resultado)
