import base64
import importlib.util
import json
import os
import xmlrpc.client
from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

PROXY = 'odoo.addons.conexion_incomel.models.xmlrpc_client.xmlrpc.client.ServerProxy'


def _leer(rec):
    """Contenido del archivo «resultado» ya decodificado."""
    return json.loads(base64.b64decode(rec.resultado).decode('utf-8'))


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
        self.assertEqual(_leer(self.descarga), datos)
        self.assertEqual(self.descarga.resultado_nombre, 'resultado.json')
        self.assertEqual(self.descarga.resultado_resumen, '1 registros descargados.')
        self.assertTrue(self.descarga.fecha_descarga)
        llamada = [c for c in obj.execute_kw.call_args_list if c.args[4] == 'search_read'][0]
        self.assertEqual(llamada.args[6]['fields'], ['name'])
        self.assertEqual(llamada.args[5], [[('name', 'ilike', 'a')]])

    def test_descargar_falla(self):
        factory, _, _ = _proxies(fail=xmlrpc.client.Fault(1, 'Boom'))
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()
        self.assertEqual(self.descarga.state, 'fallida')
        self.assertIn('Boom', self.descarga.resultado_resumen)
        self.assertNotIn('api_key', self.descarga.resultado_resumen)
        self.assertFalse(self.descarga.resultado)

    def test_cargar_crea_registros(self):
        self.descarga.write({'state': 'obtenido', 'resultado': base64.b64encode(
            json.dumps([{'id': 5, 'name': 'Etiqueta INCOMEL T11', 'color': 3}]).encode())})
        self.descarga.action_cargar()
        self.assertEqual(self.descarga.state, 'cargado')
        self.assertTrue(self.env['res.partner.category'].search(
            [('name', '=', 'Etiqueta INCOMEL T11')]))

    def _cargar_json(self, modelo, filas):
        desc = self.env['conexion.incomel.descarga'].create({
            'name': 'Carga v5', 'conexion_id': self.conexion.id,
            'model_id': self.env['ir.model']._get(modelo).id, 'state': 'obtenido',
            'resultado': base64.b64encode(json.dumps(filas).encode())})
        return desc._cargar()

    def test_v13_producto_duplicado_por_codigo_de_barras_se_actualiza(self):
        prod = self.env['product.product'].create({'name': 'Viejo', 'barcode': 'BC-V13'})
        creados, actualizados, _ = self._cargar_json(
            'product.product', [{'name': 'Nuevo', 'barcode': 'BC-V13'}])
        self.assertEqual((creados, actualizados), (0, 1))
        self.assertEqual(prod.name, 'Nuevo')
        self.assertEqual(self.env['product.product'].search_count([('barcode', '=', 'BC-V13')]), 1)

    def test_v13_producto_por_referencia_si_no_hay_codigo(self):
        prod = self.env['product.product'].create({'name': 'P', 'default_code': 'REF-V13'})
        creados, actualizados, _ = self._cargar_json(
            'product.product', [{'name': 'P2', 'default_code': 'REF-V13', 'barcode': False}])
        self.assertEqual((creados, actualizados), (0, 1))
        self.assertEqual(prod.name, 'P2')

    def test_v13_contacto_por_identificacion_no_pisa_con_vacios(self):
        c = self.env['res.partner'].create({'name': 'Cli', 'vat': 'CF-V13', 'phone': '123'})
        creados, actualizados, _ = self._cargar_json(
            'res.partner', [{'name': 'Cli 2', 'vat': 'CF-V13', 'phone': False, 'email': ''}])
        self.assertEqual((creados, actualizados), (0, 1))
        self.assertEqual(c.name, 'Cli 2')
        self.assertEqual(c.phone, '123')

    def test_v13_lista_de_precios_por_nombre_y_nuevo_se_crea(self):
        lista = self.env['product.pricelist'].create({'name': 'LISTA V13'})
        creados, actualizados, _ = self._cargar_json(
            'product.pricelist', [{'name': 'LISTA V13'}, {'name': 'LISTA V13 NUEVA'}])
        self.assertEqual((creados, actualizados), (1, 1))
        self.assertEqual(self.env['product.pricelist'].search_count([('name', '=', 'LISTA V13')]), 1)
        self.assertTrue(lista.exists())

    def test_cargar_solo_en_obtenido(self):
        with self.assertRaises(UserError):
            self.descarga.action_cargar()

    def test_cargar_json_invalido_no_cambia_estado(self):
        self.descarga.write({'state': 'obtenido', 'resultado': base64.b64encode(b'no es json')})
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
        self.assertTrue(mala.resultado_resumen)
        self.assertEqual(self.descarga.state, 'cargado')

    def test_cron_falla_la_carga_deja_error_en_el_registro(self):
        self.descarga.descarga_recurrente = True
        factory, _, _ = _proxies(search_read=[{'id': 1, 'name': 'X'}])
        with patch(PROXY, side_effect=factory), patch.object(
                type(self.env['res.partner.category']), 'create',
                side_effect=ValueError('boom')):
            self.env['conexion.incomel.descarga']._cron_descarga_recurrente()
        self.assertEqual(self.descarga.state, 'fallida')
        self.assertIn('boom', self.descarga.resultado_resumen)

    # ------------------------------------------------------------ versión 1.2
    def test_v12_resultado_es_archivo(self):
        campo = self.env['conexion.incomel.descarga']._fields['resultado']
        self.assertEqual(campo.type, 'binary')
        self.assertTrue(campo.attachment)

    def test_v12_cargar_sin_archivo(self):
        self.descarga.state = 'obtenido'
        with self.assertRaisesRegex(UserError, 'No hay un archivo'):
            self.descarga.action_cargar()

    def test_v12_volver_a_obtener_sobrescribe(self):
        factory, _, _ = _proxies(search_read=[{'id': 1, 'name': 'Uno'}])
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()
        self.assertEqual(self.descarga.state, 'obtenido')
        factory, _, _ = _proxies(search_read=[{'id': 1, 'name': 'Uno'}, {'id': 2, 'name': 'Dos'}])
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()          # permitido desde «Datos obtenidos»
        self.assertEqual(self.descarga.state, 'obtenido')
        self.assertEqual(len(_leer(self.descarga)), 2)
        self.assertEqual(self.descarga.resultado_resumen, '2 registros descargados.')

    def test_v12_no_se_vuelve_a_obtener_si_ya_se_cargo(self):
        self.descarga.state = 'cargado'
        with self.assertRaises(UserError):
            self.descarga.action_descargar()

    def test_v12_falla_al_volver_a_obtener_descarta_el_archivo(self):
        factory, _, _ = _proxies(search_read=[{'id': 1, 'name': 'Uno'}])
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()
        factory, _, _ = _proxies(fail=xmlrpc.client.Fault(1, 'Boom'))
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()
        self.assertEqual(self.descarga.state, 'fallida')
        self.assertFalse(self.descarga.resultado)

    def test_v12_omitir_no_visibles_agrega_el_campo_al_dominio(self):
        self.descarga.campo_visibilidad_crm = ' x_no_crm '
        self.descarga.omitir_no_visibles_crm = True
        factory, _, obj = _proxies(search_read=[])
        with patch(PROXY, side_effect=factory):
            self.descarga.action_descargar()
        llamada = [c for c in obj.execute_kw.call_args_list if c.args[4] == 'search_read'][0]
        self.assertEqual(llamada.args[5], [[('name', 'ilike', 'a'), ('x_no_crm', '=', False)]])
        # el dominio guardado no cambia
        self.assertEqual(self.descarga.domain, "[('name', 'ilike', 'a')]")

    def test_v12_omitir_con_dominio_vacio_y_con_o(self):
        self.descarga.campo_visibilidad_crm = 'x_no_crm'
        self.descarga.omitir_no_visibles_crm = True
        self.descarga.domain = '[]'
        self.assertEqual(self.descarga._dominio_descarga(), [('x_no_crm', '=', False)])
        self.descarga.domain = "['|', ('a', '=', 1), ('b', '=', 2)]"
        self.assertEqual(self.descarga._dominio_descarga(),
                         ['|', ('a', '=', 1), ('b', '=', 2), ('x_no_crm', '=', False)])

    def test_v12_omitir_sin_campo_configurado_da_error_claro(self):
        self.descarga.omitir_no_visibles_crm = True
        self.descarga.campo_visibilidad_crm = False
        factory, _, obj = _proxies()
        with patch(PROXY, side_effect=factory):
            with self.assertRaisesRegex(UserError, 'campo de visibilidad'):
                self.descarga.action_descargar()
        self.assertEqual(self.descarga.state, 'borrador')
        self.assertFalse([c for c in obj.execute_kw.call_args_list if c.args[4] == 'search_read'])

    def test_v12_sin_omitir_no_se_toca_el_dominio(self):
        self.descarga.campo_visibilidad_crm = 'x_no_crm'
        self.assertFalse(self.descarga.omitir_no_visibles_crm)
        self.assertEqual(self.descarga._dominio_descarga(), [('name', 'ilike', 'a')])

    def test_v12_migracion_convierte_texto_a_archivo(self):
        ruta = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                            'migrations', '19.0.1.2.0', 'post-migrate.py')
        spec = importlib.util.spec_from_file_location('post_migrate_1_2_0', ruta)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        ok = self.descarga.copy({'name': 'Vieja ok', 'state': 'obtenido'})
        mala = self.descarga.copy({'name': 'Vieja fallida', 'state': 'fallida'})
        cr = self.env.cr
        cr.execute('ALTER TABLE conexion_incomel_descarga ADD COLUMN resultado text')
        cr.execute('UPDATE conexion_incomel_descarga SET resultado = %s WHERE id = %s',
                   (json.dumps([{'id': 1, 'name': 'Ñandú'}, {'id': 2}], ensure_ascii=False), ok.id))
        cr.execute('UPDATE conexion_incomel_descarga SET resultado = %s WHERE id = %s',
                   ('No se pudo conectar', mala.id))
        modulo.migrate(cr, '19.0.1.1.0')
        ok.invalidate_recordset()
        mala.invalidate_recordset()
        self.assertEqual(_leer(ok), [{'id': 1, 'name': 'Ñandú'}, {'id': 2}])
        self.assertEqual((ok.resultado_nombre, ok.resultado_resumen), ('resultado.json', '2 registros descargados.'))
        self.assertFalse(mala.resultado)
        self.assertEqual(mala.resultado_resumen, 'No se pudo conectar')
        modulo.migrate(cr, '19.0.1.1.0')   # segunda vez: no hace nada

    # ---- parte 6
    def test_v14_campo_visibilidad_es_por_descarga(self):
        self.assertNotIn('campo_visibilidad_crm', self.conexion._fields)
        otra = self.descarga.copy({'name': 'Otra', 'campo_visibilidad_crm': 'x_otro'})
        self.descarga.omitir_no_visibles_crm = otra.omitir_no_visibles_crm = True
        self.descarga.campo_visibilidad_crm = 'x_uno'
        self.assertEqual(self.descarga._dominio_descarga()[-1], ('x_uno', '=', False))
        self.assertEqual(otra._dominio_descarga()[-1], ('x_otro', '=', False))

    def _cargar_almacenes(self, filas):
        import base64 as b64
        descarga = self.env['conexion.incomel.descarga'].create({
            'name': 'Almacenes', 'conexion_id': self.conexion.id,
            'model_id': self.env['ir.model']._get('stock.warehouse').id,
            'state': 'obtenido',
            'resultado': b64.b64encode(json.dumps(filas).encode())})
        return descarga._cargar()

    def test_v14_almacen_mismo_nombre_se_actualiza(self):
        Wh = self.env['stock.warehouse']
        wh = Wh.create({'name': 'Bodega Test6', 'code': 'BT6'})
        antes = Wh.search_count([])
        creados, actualizados, _ = self._cargar_almacenes(
            [{'id': 1, 'name': 'Bodega Test6', 'code': 'BT6'}])
        self.assertEqual((creados, actualizados), (0, 1))
        self.assertEqual(Wh.search_count([]), antes)
        self.assertTrue(wh.exists())

    def test_v15_almacen_mismo_codigo_actualiza_nombre(self):
        Wh = self.env['stock.warehouse']
        wh = Wh.create({'name': 'Bodega Uno7', 'code': 'BU7'})
        antes = Wh.search_count([])
        creados, actualizados, _ = self._cargar_almacenes(
            [{'id': 2, 'name': 'Bodega Renombrada7', 'code': 'BU7', 'active': False}])
        self.assertEqual((creados, actualizados), (0, 1))
        self.assertEqual(Wh.search_count([]), antes)
        self.assertEqual(wh.name, 'Bodega Renombrada7')
        self.assertEqual(wh.code, 'BU7')
        self.assertTrue(wh.active)   # nunca se archiva

    def test_v15_almacen_codigo_nuevo_se_crea(self):
        creados, actualizados, _ = self._cargar_almacenes(
            [{'id': 3, 'name': 'Bodega Nueva7', 'code': 'BN7'}])
        self.assertEqual((creados, actualizados), (1, 0))

    def test_v15_adaptar_producto_v17(self):
        d = self.descarga
        r = d._adaptar_version('product.template', {'name': 'X', 'detailed_type': 'product', 'type': 'product'})
        self.assertEqual((r['type'], r['is_storable']), ('consu', True))
        self.assertNotIn('detailed_type', r)
        r = d._adaptar_version('product.template', {'type': 'service'})
        self.assertEqual(r['type'], 'service')
        self.assertNotIn('is_storable', r)

    def test_v15_cargar_producto_v17_tipo_product(self):
        import base64 as b64
        descarga = self.env['conexion.incomel.descarga'].create({
            'name': 'Prod', 'conexion_id': self.conexion.id,
            'model_id': self.env['ir.model']._get('product.template').id,
            'state': 'obtenido',
            'resultado': b64.b64encode(json.dumps([{
                'id': 9, 'name': 'Prod v17', 'default_code': 'P17-X', 'detailed_type': 'product',
                'type': 'product', 'campo_que_no_existe': 5}]).encode())})
        creados, _, _ = descarga._cargar()
        self.assertEqual(creados, 1)
        prod = self.env['product.template'].search([('default_code', '=', 'P17-X')])
        self.assertEqual(prod.type, 'consu')
        self.assertTrue(prod.is_storable)
