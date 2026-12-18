{
    'name': 'CRM Incomel',
    'version': '19.0.1.0.0',
    'category': 'Sales/CRM',
    'summary': 'Lista de precios y líneas de venta en oportunidades; confirma la venta en el Odoo de Incomel',
    'description': """
Agrega a las oportunidades del CRM la lista de precios, la moneda y una pestaña
«Líneas de la venta». Con el botón «Confirmar venta» crea una orden de venta en el
Odoo de Incomel usando la conexión definida en la configuración del CRM.
    """,
    'author': 'Xetechs',
    'license': 'LGPL-3',
    'depends': ['conexion_incomel', 'crm', 'sale'],
    'data': [
        'security/ir.model.access.csv',
        'views/crm_lead_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
    'application': False,
}
