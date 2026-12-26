import base64
import json
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

PROXY = 'odoo.addons.conexion_incomel.models.xmlrpc_client._proxy'


@tagged('post_install', '-at_install')
class TestP12Contactos(TransactionCase):
    """Escritas sin ejecutar (no hay Odoo en el entorno de desarrollo)."""

    def _descarga(self, registros, state='obtenido'):
        conexion = self.env['conexion.incomel.conexion'].create(
            {'name': 'c', 'url': 'https://x.test', 'db_name': 'd', 'username': 'u', 'api_key': 'k'})
        desc = self.env['conexion.incomel.descarga'].create({
            'name': 'Contactos', 'conexion_id': conexion.id,
            'model_id': self.env['ir.model']._get('res.partner').id})
        desc.write({'resultado': base64.b64encode(json.dumps(registros).encode()),
                    'state': state})
        return desc

    def test_hijo_con_mismo_vat_que_la_empresa_no_crea_ciclo(self):
        regs = [
            {'id': 1, 'name': 'Empresa P12', 'vat': '9988776', 'parent_id': False},
            {'id': 2, 'name': 'Juan P12', 'vat': '9988776', 'parent_id': [1, 'Empresa P12'],
             'email': 'juan@p12.test'},
        ]
        desc = self._descarga(regs)
        desc._cargar()
        empresa = self.env['res.partner'].search([('name', '=', 'Empresa P12')])
        juan = self.env['res.partner'].search([('name', '=', 'Juan P12')])
        self.assertEqual(len(empresa), 1)
        self.assertEqual(juan.parent_id, empresa)
        self.assertFalse(empresa.parent_id)
        # Cargar de nuevo actualiza, no duplica ni forma ciclos.
        desc.state = 'obtenido'
        desc._cargar()
        self.assertEqual(self.env['res.partner'].search_count([('name', '=', 'Juan P12')]), 1)
        self.assertFalse(empresa.parent_id)

    def test_padre_despues_del_hijo(self):
        regs = [
            {'id': 2, 'name': 'Ana P12', 'parent_id': [1, 'Empresa B P12']},
            {'id': 1, 'name': 'Empresa B P12', 'parent_id': False},
        ]
        self._descarga(regs)._cargar()
        ana = self.env['res.partner'].search([('name', '=', 'Ana P12')])
        self.assertEqual(ana.parent_id.name, 'Empresa B P12')

    def test_padre_apunta_a_si_mismo(self):
        regs = [{'id': 5, 'name': 'Solo P12', 'parent_id': [5, 'Solo P12']}]
        desc = self._descarga(regs)
        _creados, _act, avisos = desc._cargar()
        solo = self.env['res.partner'].search([('name', '=', 'Solo P12')])
        self.assertFalse(solo.parent_id)
        self.assertTrue(any('Solo P12' in a for a in avisos))

    def test_ciclo_entre_dos_contactos_se_omite(self):
        regs = [
            {'id': 1, 'name': 'A P12', 'parent_id': [2, 'B P12']},
            {'id': 2, 'name': 'B P12', 'parent_id': [1, 'A P12']},
        ]
        desc = self._descarga(regs)
        _c, _a, avisos = desc._cargar()
        a = self.env['res.partner'].search([('name', '=', 'A P12')])
        b = self.env['res.partner'].search([('name', '=', 'B P12')])
        self.assertEqual(desc.state, 'cargado')
        self.assertFalse(a.parent_id == b and b.parent_id == a)  # no hay ciclo
        self.assertTrue(avisos)

    def test_volver_a_consultar_desde_cargado(self):
        desc = self._descarga([], state='cargado')
        with patch.object(type(desc), '_descargar', autospec=True, return_value=True) as mock:
            desc.action_reconsultar()
        mock.assert_called_once()
        self.assertEqual(desc.state, 'borrador')  # _descargar está simulado: no cambió el estado

    def test_volver_a_consultar_solo_desde_cargado(self):
        desc = self._descarga([], state='obtenido')
        with self.assertRaises(UserError):
            desc.action_reconsultar()
