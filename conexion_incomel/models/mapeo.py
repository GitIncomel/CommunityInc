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
    # «No. Celular»: en el remoto puede ser un campo propio o el estándar «mobile» (ver
    # FALLBACK_REMOTO). Primero se buscan nombres propios y la etiqueta visible.
    ('incomel_celular', ('NO. CELULAR', 'NO CELULAR', 'NUMERO CELULAR', 'NUMERO DE CELULAR', 'CELULAR'),
     ('x_studio_no_celular', 'x_no_celular', 'x_studio_celular', 'x_celular',
      'x_studio_numero_celular'), ('char',)),
    # Lista de precios: campo estándar de Odoo; se enlaza por nombre (ver descarga.py).
    ('property_product_pricelist', ('LISTA DE PRECIOS',),
     ('property_product_pricelist',), ('many2one',)),
)

# Si ningún nombre/etiqueta coincide, se usa este campo remoto estándar (si existe y es del tipo).
FALLBACK_REMOTO = {'incomel_celular': 'mobile'}

# Campos de res.partner que siempre se leen de forma explícita (además de los almacenados).
CAMPOS_CONTACTO_EXPLICITOS = ('lang', 'mobile', 'phone', 'type', 'parent_id')

# Clave remota guardada en el registro local para no duplicar al volver a cargar.
CAMPO_CLAVE_REMOTA = 'incomel_clave_remota'
MODELOS_CLAVE_REMOTA = ('res.partner', 'product.template')

# Campos de res.partner cuyo vacío remoto identifica a un contacto hijo sin nombre propio.
CAMPOS_CLAVE_HIJO = ('name', 'street', 'city', 'email', 'phone')
IDIOMAS_ES_ORDEN = ('es_419', 'es_ES', 'es_MX', 'es_CO', 'es_AR')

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


def idioma_local_para(codigo, activos):
    """Idioma local para el código remoto `codigo`. `activos`: códigos activos aquí.

    Mismo código si está activo; si es español, el español activo más cercano (es_419, es_ES,
    ...); si no hay equivalente devuelve '' (no se cambia el idioma del contacto).
    """
    codigo = (codigo or '').strip()
    if not codigo:
        return ''
    activos = set(activos or ())
    if codigo in activos:
        return codigo
    if codigo.lower().startswith('es'):
        for alterno in IDIOMAS_ES_ORDEN:
            if alterno in activos:
                return alterno
        for alterno in sorted(activos):
            if alterno.lower().startswith('es'):
                return alterno
    return ''


def clave_remota(url, db, id_remoto):
    """Clave única «servidor#base#id» de un registro remoto, o False si no hay id."""
    if id_remoto in (None, False, ''):
        return False
    return '%s#%s#%s' % ((url or '').strip().rstrip('/').lower(), (db or '').strip(), id_remoto)
