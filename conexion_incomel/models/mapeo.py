"""Campos personalizados del Odoo de Incomel (v17) y su equivalente local.

Sin dependencias de Odoo (fácil de probar). Los nombres técnicos remotos no se conocen con
certeza (solo hay capturas de pantalla), así que cada campo se busca en este orden:
1. el nombre configurado en el parámetro del sistema `conexion_incomel.campo.<campo_local>`;
2. la lista de nombres probables (CANDIDATOS);
3. la etiqueta visible del campo remoto (texto normalizado, sin acentos ni mayúsculas).
"""
import unicodedata

PARAM_PREFIJO = 'conexion_incomel.campo.'
PARAM_IDIOMA_ALTERNOS = 'conexion_incomel.idiomas_alternos'
IDIOMA_DEFECTO = 'es_GT'
IDIOMAS_ALTERNOS = ('es_ES', 'es_419')

TIPOS_TEXTO = ('char', 'text', 'selection', 'many2one', 'html')

# (campo local, etiquetas exactas normalizadas, nombres probables, tipos remotos admitidos)
MAPEO_PRODUCTO = (
    ('incomel_modelo', ('MODELO',),
     ('x_studio_modelo', 'x_modelo', 'x_studio_model'), TIPOS_TEXTO),
    ('incomel_marca', ('MARCA',),
     ('x_studio_marca', 'x_marca', 'x_studio_brand'), TIPOS_TEXTO),
    ('incomel_generico', ('GENERICO',),
     ('x_studio_generico', 'x_generico', 'x_studio_genericos'), TIPOS_TEXTO),
    ('incomel_garantia', ('GARANTIA',),
     ('x_studio_garantia', 'x_garantia'), TIPOS_TEXTO + ('integer', 'float')),
    ('incomel_color', ('COLOR',),
     ('x_studio_color', 'x_color'), TIPOS_TEXTO),
    ('incomel_sale_warehouse', ('SALE WAREHOUSE',),
     ('sale_warehouse_id', 'x_studio_sale_warehouse', 'sale_warehouse', 'x_sale_warehouse', 'x_studio_almacen_venta'),
     ('many2one', 'char')),
)

MAPEO_CONTACTO = (
    ('incomel_dpi', ('DPI',), ('documento_personal_identificacion', 'x_studio_dpi', 'x_dpi', 'dpi'), TIPOS_TEXTO),
    ('incomel_pasaporte', ('PASAPORTE',),
     ('pasaporte', 'x_studio_pasaporte', 'x_pasaporte', 'passport_id'), TIPOS_TEXTO),
    ('incomel_registro_fiscal', ('NO. REGISTRO FISCAL', 'NO REGISTRO FISCAL', 'REGISTRO FISCAL'),
     ('x_studio_no_registro_fiscal', 'x_studio_registro_fiscal', 'x_registro_fiscal'),
     TIPOS_TEXTO),
    ('incomel_genero', ('GENERO',),
     ('x_studio_genero', 'x_genero', 'gender'), TIPOS_TEXTO),
    ('incomel_fecha_nacimiento', ('FECHA DE NACIMIENTO',),
     ('x_studio_fecha_de_nacimiento', 'x_studio_fecha_nacimiento', 'x_fecha_nacimiento',
      'birthdate_date', 'birthdate'), ('date', 'datetime', 'char')),
    ('incomel_tipo_contacto', ('TIPO DE CONTACTO',),
     ('x_studio_tipo_de_contacto', 'x_studio_tipo_contacto', 'x_tipo_contacto'), TIPOS_TEXTO),
    ('incomel_tipo_cliente', ('TIPO CLIENTE', 'TIPO DE CLIENTE'),
     ('x_studio_tipo_cliente', 'x_studio_tipo_de_cliente', 'x_tipo_cliente'), TIPOS_TEXTO),
    ('incomel_pequeno_contribuyente', ('PEQUENO CONTRIBUYENTE',),
     ('pequenio_contribuyente', 'x_studio_pequeno_contribuyente', 'x_studio_pequeno_contribuyente_1',
      'x_pequeno_contribuyente'), ('boolean',)),
    # Lista de precios: campo estándar de Odoo; se enlaza por nombre (ver descarga.py).
    ('property_product_pricelist', ('LISTA DE PRECIOS',),
     ('property_product_pricelist',), ('many2one',)),
)

# Campos de la plantilla del producto que se leen siempre de forma explícita (además de todos los
# almacenados). En product.product casi todos son heredados de la plantilla y NO son almacenados,
# por eso una lectura «solo almacenados» de product.product no los traía (causa de la parte 10).
CAMPOS_PLANTILLA_PRODUCTO = (
    'name', 'list_price', 'standard_price', 'categ_id', 'uom_id', 'uom_po_id', 'type',
    'detailed_type', 'description_sale', 'sale_ok', 'purchase_ok', 'company_id',
)
PARAM_CAMPOS_EXTRA = 'conexion_incomel.campos_extra.'   # + modelo: nombres remotos separados por coma
CAMPOS_NO_COPIAR_PRODUCTO = ('product_tmpl_id', 'product_variant_ids', 'product_variant_id')

MAPEOS = {
    'product.template': MAPEO_PRODUCTO,
    'product.product': MAPEO_PRODUCTO,
    'res.partner': MAPEO_CONTACTO,
}

CLAVE_MAPEADO = '__incomel__'   # dentro de cada registro descargado: {campo_local: valor}
CLAVE_MONEDA_LISTA = '_moneda_lista'
CLAVE_ETIQUETAS = '_etiquetas'


def normalizar(texto):
    texto = unicodedata.normalize('NFD', texto or '')
    texto = ''.join(c for c in texto if unicodedata.category(c) != 'Mn')
    return ' '.join(texto.upper().split())


def resolver_campo(campos, configurado, candidatos, etiquetas, tipos):
    """Nombre del campo remoto o ''. `campos` es el resultado de fields_get."""
    for nombre in ([configurado] if configurado else []) + list(candidatos):
        if nombre in campos:
            return nombre
    for nombre, info in sorted(campos.items()):
        if tipos and info.get('type') not in tipos:
            continue
        if normalizar(info.get('string') or '') in etiquetas:
            return nombre
    return ''


def convertir_valor(valor, info):
    """Valor remoto → valor simple (texto, fecha, booleano o número).

    many2one → nombre; selection → etiqueta; vacío → False (salvo booleano).
    """
    tipo = (info or {}).get('type')
    if tipo == 'boolean':
        return bool(valor)
    if valor is False or valor is None or valor == '':
        return False
    if tipo == 'many2one':
        if isinstance(valor, (list, tuple)) and len(valor) > 1:
            return valor[1]
        return False
    if tipo == 'selection':
        etiquetas = dict(info.get('selection') or [])
        return etiquetas.get(valor, valor)
    if tipo == 'datetime' and isinstance(valor, str):
        return valor[:10]
    return valor


def elegir_idioma(codigos_activos, configurado, alternos):
    """Primer idioma de [configurado]+alternos que exista (activo) en el remoto.

    Si no se pudo consultar (`codigos_activos` vacío) se usa el configurado.
    """
    orden = [c.strip() for c in [configurado or IDIOMA_DEFECTO] + list(alternos or ()) if c and c.strip()]
    if not codigos_activos:
        return orden[0]
    for codigo in orden:
        if codigo in codigos_activos:
            return codigo
    return ''
