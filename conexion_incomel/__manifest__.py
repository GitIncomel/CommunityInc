{
    'name': 'Conexión INCOMEL',
    'version': '19.0.1.8.2',
    'category': 'Sales/CRM',
    'summary': 'Conexión XML-RPC a otro Odoo para descargar y cargar información',
    'description': """
Permite definir conexiones XML-RPC hacia otro sistema Odoo, probarlas,
descargar datos de un modelo (con dominio) y cargarlos en este sistema.
    """,
    'author': 'Xetechs',
    'license': 'LGPL-3',
    'depends': ['base', 'crm', 'product', 'stock'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'views/conexion_views.xml',
        'views/campos_views.xml',
        'views/descarga_views.xml',
        'views/menus.xml',
        'data/ir_cron.xml',
    ],
    'installable': True,
    'application': False,
}
