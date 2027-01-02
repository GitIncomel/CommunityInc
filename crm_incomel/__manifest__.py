{
    'name': 'CRM Incomel',
    'version': '19.0.1.8.15',
    'category': 'Sales/CRM',
    'summary': 'Lista de precios y líneas de venta en oportunidades; confirma la venta en el Odoo de Incomel',
    'description': """
Agrega a las oportunidades del CRM la lista de precios, la moneda y una pestaña
«Líneas de la venta». Con el botón «Confirmar venta» crea una orden de venta en el
Odoo de Incomel usando la conexión definida en la configuración del CRM.
Con la conexión activa, al agregar un producto se consulta el precio y la disponibilidad
por almacén antes de crear la línea. El asistente permite además «Consulta de producto»:
trae de Incomel un producto por código de barras y lo crea aquí si no existe.
    """,
    'author': 'Xetechs',
    'license': 'LGPL-3',
    'depends': ['conexion_incomel', 'crm', 'sale', 'stock', 'web'],
    'assets': {
        'web.assets_backend': [
            'crm_incomel/static/src/js/pricelist_confirm_field.js',
            'crm_incomel/static/src/js/disponibilidad_seleccion_field.js',
        ],
    },
    'data': [
        'security/ir.model.access.csv',
        'data/ir_sequence.xml',
        'views/crm_lead_views.xml',
        'wizard/disponibilidad_wizard_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
    'application': False,
}
