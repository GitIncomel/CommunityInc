import base64
import json

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.conexion_incomel.models import mapeo


@tagged('post_install', '-at_install')
class TestP13Contactos(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    def _descarga(self, registros, state='obtenido'):
        conexion = self.env['conexion.incomel.conexion'].create(
            {'name': 'c13', 'url': 'https://x13.test', 'db_name': 'd', 'username': 'u',
             'api_key': 'k'})
        desc = self.env['conexion.incomel.descarga'].create({
            'name': 'Contactos 13', 'conexion_id': conexion.id,
            'model_id': self.env['ir.model']._get('res.partner').id})
        desc.write({'resultado': base64.b64encode(json.dumps(registros).encode()),
                    'state': state})
        return desc

    # ---- idioma
    def test_idioma_local_para(self):
        self.assertEqual(mapeo.idioma_local_para('es_GT', {'en_US', 'es_GT'}), 'es_GT')
        self.assertEqual(mapeo.idioma_local_para('es_GT', {'en_US', 'es_ES', 'es_419'}), 'es_419')
        self.assertEqual(mapeo.idioma_local_para('es_GT', {'en_US', 'es_ES'}), 'es_ES')
        self.assertEqual(mapeo.idioma_local_para('es_GT', {'en_US'}), '')
        self.assertEqual(mapeo.idioma_local_para('fr_FR', {'en_US', 'es_ES'}), '')
        self.assertEqual(mapeo.idioma_local_para(False, {'en_US'}), '')

    def test_carga_idioma_espanol(self):
        activos = set(self.env['res.lang'].search([('active', '=', True)]).mapped('code'))
        esperado = mapeo.idioma_local_para('es_GT', activos)
        if not esperado:
            self.skipTest('No hay ningún español activo en la base de pruebas')
        self._descarga([{'id': 1, 'name': 'Idioma P13', 'lang': 'es_GT'}])._cargar()
        self.assertEqual(self.env['res.partner'].search([('name', '=', 'Idioma P13')]).lang, esperado)

    def test_idioma_vacio_no_pisa(self):
        p = self.env['res.partner'].create({'name': 'Idioma vacío P13', 'vat': 'V13001'})
        self._descarga([{'id': 2, 'name': 'Idioma vacío P13', 'vat': 'V13001', 'lang': False}])._cargar()
        self.assertEqual(p.lang, self.env['res.partner'].browse(p.id).lang)

    # ---- No. Celular
    def test_campo_celular_existe_y_se_mapea(self):
        self.assertIn('incomel_celular', self.env['res.partner']._fields)
        self.assertEqual(self.env['res.partner']._fields['incomel_celular'].string, 'No. Celular')
        locales = [m[0] for m in mapeo.MAPEO_CONTACTO]
        self.assertIn('incomel_celular', locales)

    def test_resolver_celular_por_etiqueta_y_mobile(self):
        campos = {'x_studio_numero': {'type': 'char', 'string': 'No. Celular'}}
        m = [m for m in mapeo.MAPEO_CONTACTO if m[0] == 'incomel_celular'][0]
        self.assertEqual(mapeo.resolver_campo(campos, '', m[2], m[1], m[3]), 'x_studio_numero')

    def test_carga_celular(self):
        desc = self._descarga([{'id': 3, 'name': 'Celular P13',
                                mapeo.CLAVE_MAPEADO: {'incomel_celular': '5675-9195'}}])
        desc._cargar()
        self.assertEqual(
            self.env['res.partner'].search([('name', '=', 'Celular P13')]).incomel_celular,
            '5675-9195')

    # ---- duplicados
    def _regs_hijo_sin_nombre(self):
        return [
            {'id': 10, 'name': 'AMELIA P13', 'parent_id': False},
            {'id': 11, 'name': False, 'type': 'other', 'street': 'Calle 1', 'city': 'Zona 3',
             'parent_id': [10, 'AMELIA P13']},
        ]

    def _hijos(self):
        madre = self.env['res.partner'].search([('name', '=', 'AMELIA P13')])
        return self.env['res.partner'].with_context(active_test=False).search(
            [('parent_id', '=', madre.id)])

    def test_hijo_sin_nombre_no_se_duplica_al_recargar(self):
        desc = self._descarga(self._regs_hijo_sin_nombre())
        desc._cargar()
        self.assertEqual(len(self._hijos()), 1)
        for _i in range(2):
            desc.state = 'obtenido'
            desc._cargar()
        self.assertEqual(len(self._hijos()), 1)
        self.assertTrue(self._hijos().incomel_clave_remota)

    def test_hijo_sin_nombre_antiguo_sin_clave_se_reutiliza(self):
        madre = self.env['res.partner'].create({'name': 'AMELIA P13'})
        viejo = self.env['res.partner'].create({
            'parent_id': madre.id, 'type': 'other', 'street': 'Calle 1', 'city': 'Zona 3'})
        self._descarga(self._regs_hijo_sin_nombre())._cargar()
        self.assertEqual(self._hijos(), viejo)
        self.assertTrue(viejo.incomel_clave_remota)

    def test_mismo_hijo_dos_veces_en_la_misma_carga(self):
        regs = self._regs_hijo_sin_nombre()
        regs.append(dict(regs[1]))
        self._descarga(regs)._cargar()
        self.assertEqual(len(self._hijos()), 1)

    def test_hijos_distintos_sin_nombre_no_se_mezclan(self):
        regs = self._regs_hijo_sin_nombre()
        regs.append({'id': 12, 'name': False, 'type': 'other', 'street': 'Calle 2',
                     'city': 'Zona 3', 'parent_id': [10, 'AMELIA P13']})
        self._descarga(regs)._cargar()
        self.assertEqual(len(self._hijos()), 2)

    def test_clave_remota(self):
        self.assertEqual(mapeo.clave_remota('https://A.test/', 'db', 5), 'https://a.test#db#5')
        self.assertFalse(mapeo.clave_remota('u', 'db', None))
