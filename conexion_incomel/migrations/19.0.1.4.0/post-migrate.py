"""19.0.1.4.0: «Campo de visibilidad CRM (remoto)» pasa de la conexión a cada descarga.

La columna antigua `campo_visibilidad_crm` de la tabla de conexiones queda en la base (Odoo no
borra columnas). Su valor se copia a todas las descargas de esa conexión (las que no tenían valor
en la conexión quedan con el predeterminado). Se ejecuta una sola vez.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'conexion_incomel_conexion'
           AND column_name = 'campo_visibilidad_crm' AND table_schema = current_schema()""")
    if not cr.fetchone():
        return
    # Al crear la columna nueva Odoo rellena las filas existentes con el valor por defecto
    # ('x_studio_visible_crmc'); aquí se pisa con el valor que tenía su conexión (si no estaba
    # vacío). Esta migración corre una sola vez, antes nadie pudo editar el campo nuevo.
    cr.execute("""
        UPDATE conexion_incomel_descarga d
           SET campo_visibilidad_crm = TRIM(c.campo_visibilidad_crm)
          FROM conexion_incomel_conexion c
         WHERE c.id = d.conexion_id
           AND NULLIF(TRIM(c.campo_visibilidad_crm), '') IS NOT NULL""")
    _logger.info('conexion_incomel 19.0.1.4.0: campo de visibilidad copiado a %s descargas.',
                 cr.rowcount)
