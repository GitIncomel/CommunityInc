from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    incomel_modelo = fields.Char(string='Modelo', copy=False)
    incomel_marca = fields.Char(string='Marca', copy=False)
    incomel_generico = fields.Char(string='Genérico', copy=False)
    incomel_garantia = fields.Char(string='Garantía', copy=False)
    incomel_color = fields.Char(string='Color', copy=False)
    incomel_sale_warehouse = fields.Many2one(
        'stock.warehouse', string='Sale Warehouse', copy=False, ondelete='set null',
        help='Almacén de venta del producto en Incomel (se enlaza por código y luego por nombre).')
    incomel_clave_remota = fields.Char(
        string='Clave del registro remoto', copy=False, index=True, readonly=True,
        help='Identifica el producto en el sistema de origen (servidor, base e id). La carga '
             'la usa para actualizar el mismo producto en vez de crearlo otra vez.')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    incomel_dpi = fields.Char(string='DPI', copy=False)
    incomel_pasaporte = fields.Char(string='Pasaporte', copy=False)
    incomel_registro_fiscal = fields.Char(string='No. Registro Fiscal', copy=False)
    incomel_genero = fields.Char(string='Género', copy=False)
    incomel_fecha_nacimiento = fields.Date(string='Fecha de Nacimiento', copy=False)
    incomel_tipo_contacto = fields.Char(string='Tipo de Contacto', copy=False)
    incomel_tipo_cliente = fields.Char(string='Tipo Cliente', copy=False)
    incomel_pequeno_contribuyente = fields.Boolean(string='Pequeño Contribuyente', copy=False)
    incomel_celular = fields.Char(string='No. Celular', copy=False)
    incomel_clave_remota = fields.Char(
        string='Clave del registro remoto', copy=False, index=True, readonly=True,
        help='Identifica el contacto en el sistema de origen (servidor, base e id). La carga '
             'la usa para actualizar el mismo contacto en vez de crearlo otra vez.')

