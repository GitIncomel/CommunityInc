from unittest.mock import patch

from odoo.tests.common import TransactionCase

from .test_crm_incomel import PROXY, FakeRemoto, _factory


class FakeRemotoChasis(FakeRemoto):
    """Remoto con chasis many2one a stock.lot, lectura de líneas y escritura."""

    def __init__(self, lotes=None, guarda_chasis=True, **kw):
        super().__init__(**kw)
        self.lotes = lotes if lotes is not None else {'CH-9': [501]}
        self.guarda_chasis = guarda_chasis
        self.escrituras = []
        self.campos_linea = {
            'product_uom_id': {'type': 'many2one'},
            'x_studio_chasis': {'type': 'many2one', 'string': 'Chasis', 'relation': 'stock.lot'}}
        self.linea_chasis = False

    def execute_kw(self, db, uid, key, model, method, args, kwargs):
        if model == 'stock.lot' and method == 'search':
            _campo, op, valor = args[0][0]
            return self.lotes.get(valor.upper() if op == '=ilike' else valor, [])
        if model == 'sale.order' and method == 'create':
            self.creados.append((model, args[0]))
            self.linea_chasis = (args[0]['order_line'][0][2].get('x_studio_chasis')
                                 if self.guarda_chasis else False)
            return 99
        if model == 'sale.order' and method == 'read' and kwargs.get('fields') == ['order_line']:
            return [{'id': 99, 'order_line': [701]}]
        if model == 'sale.order.line' and method == 'read':
            return [{'id': 701, 'x_studio_chasis': self.linea_chasis}]
        if model == 'sale.order.line' and method == 'write':
            self.escrituras.append(args)
            self.linea_chasis = args[1]['x_studio_chasis']
            return True
        return super().execute_kw(db, uid, key, model, method, args, kwargs)


class TestChasisYDuplicar(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conexion = cls.env['conexion.incomel.conexion'].create({
            'name': 'Incomel', 'url': 'https://x.example.com', 'db_name': 'db',
            'username': 'u', 'api_key': 'SECRETO-123'})
        cls.pricelist = cls.env['product.pricelist'].create({'name': 'Tarifa'})
        cls.partner = cls.env['res.partner'].create({'name': 'Cliente P16', 'vat': 'BE0477472701'})
        cls.producto = cls.env['product.product'].create({
            'name': 'Producto P16', 'default_code': 'P1', 'list_price': 100.0})
        cls.wh = cls.env['stock.warehouse'].create({'name': 'Bodega P16', 'code': 'WH1'})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'Oportunidad P16', 'type': 'opportunity', 'partner_id': cls.partner.id,
            'pricelist_id': cls.pricelist.id,
            'line_ids': [(0, 0, {'product_id': cls.producto.id, 'product_uom_qty': 1,
                                 'warehouse_id': cls.wh.id, 'chasis': 'CH-9'})]})
        params = cls.env['ir.config_parameter'].sudo()
        params.set_param('crm_incomel.activar_conexion', 'True')
        params.set_param('crm_incomel.conexion_id', str(cls.conexion.id))

    def _confirmar(self, remoto):
        with patch(PROXY, side_effect=_factory(remoto)):
            self.lead.action_confirmar_venta_incomel()

    def test_chasis_many2one_se_envia_como_id_del_lote(self):
        remoto = FakeRemotoChasis()
        self._confirmar(remoto)
        self.assertEqual(self.lead.estado_venta, 'confirmado')
        self.assertEqual(remoto.creados[0][1]['order_line'][0][2]['x_studio_chasis'], 501)
        self.assertFalse(remoto.escrituras)

    def test_chasis_busca_sin_distinguir_mayusculas(self):
        self.lead.line_ids.write({'chasis': 'ch-9'})
        remoto = FakeRemotoChasis()
        self._confirmar(remoto)
        self.assertEqual(remoto.creados[0][1]['order_line'][0][2]['x_studio_chasis'], 501)

    def test_chasis_queda_vacio_en_remoto_se_reescribe(self):
        remoto = FakeRemotoChasis(guarda_chasis=False)
        self._confirmar(remoto)
        self.assertEqual(len(remoto.escrituras), 1)
        self.assertEqual(remoto.escrituras[0][1], {'x_studio_chasis': 501})
        self.assertNotIn('no quedó guardado', ' '.join(self.lead.message_ids.mapped('body')))

    def test_chasis_inexistente_se_avisa(self):
        remoto = FakeRemotoChasis(lotes={})
        self._confirmar(remoto)
        self.assertEqual(self.lead.estado_venta, 'confirmado')
        self.assertIn('Chasis CH-9', ' '.join(self.lead.message_ids.mapped('body')))

    def test_chasis_de_la_linea_elegido_en_el_asistente_llega_al_envio(self):
        # La línea creada como lo hace el asistente (chasis elegido, texto) viaja en el envío.
        self.lead.line_ids.unlink()
        self.env['crm.lead.line'].create({
            'lead_id': self.lead.id, 'product_id': self.producto.id,
            'warehouse_id': self.wh.id, 'chasis': 'CH-9'})
        remoto = FakeRemotoChasis()
        self._confirmar(remoto)
        self.assertEqual(remoto.creados[0][1]['order_line'][0][2]['x_studio_chasis'], 501)

    def test_duplicar_no_copia_lineas_ni_estado(self):
        self.lead.with_context(incomel_forzar=True).write({
            'estado_venta': 'confirmado', 'remote_order_id': 99, 'remote_order_name': 'S99',
            'netfinance_auth': 'AUT'})
        copia = self.lead.copy()
        self.assertFalse(copia.line_ids)
        self.assertEqual(copia.estado_venta, 'borrador')
        self.assertFalse(copia.remote_order_id)
        self.assertFalse(copia.remote_order_name)
        self.assertFalse(copia.netfinance_auth)
        self.assertFalse(copia.almacen_id)
        self.assertTrue(copia.numero_lead)
        self.assertNotEqual(copia.numero_lead, self.lead.numero_lead)
        # la copia se puede editar y recibir líneas de cualquier almacén
        copia.write({'partner_id': self.partner.id})
