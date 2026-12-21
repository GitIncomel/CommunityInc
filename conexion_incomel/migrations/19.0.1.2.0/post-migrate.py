"""19.0.1.2.0: «Resultado» pasa de texto a archivo (Binary con attachment).

La columna de texto antigua `resultado` queda en la tabla (Odoo no borra columnas). Aquí
se convierte su contenido al archivo `resultado.json` y la columna se renombra a
`resultado_texto_v1_1` (no se borra, por si hace falta revisar; se puede eliminar después).
Idempotente: si la columna antigua ya no existe, no hace nada.
"""
import base64
import json
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)
TABLA = 'conexion_incomel_descarga'
LEGACY = 'resultado_texto_v1_1'


def _es_json(texto):
    try:
        json.loads(texto)
        return True
    except ValueError:
        return False


def migrate(cr, version):
    cr.execute("""
        SELECT data_type FROM information_schema.columns
         WHERE table_name = %s AND column_name = 'resultado'
           AND table_schema = current_schema()""", (TABLA,))
    fila = cr.fetchone()
    if not fila or fila[0] not in ('text', 'character varying'):
        return
    cr.execute('SELECT id, state, resultado FROM %s WHERE resultado IS NOT NULL' % TABLA)
    filas = cr.fetchall()
    cr.execute('ALTER TABLE %s RENAME COLUMN resultado TO %s' % (TABLA, LEGACY))
    env = api.Environment(cr, SUPERUSER_ID, {})
    Descarga = env['conexion.incomel.descarga']
    convertidos = errores = 0
    for rec_id, estado, texto in filas:
        if not texto:
            continue
        rec = Descarga.browse(rec_id)
        if estado in ('obtenido', 'cargado') and _es_json(texto):
            datos = json.loads(texto)
            cantidad = len(datos) if isinstance(datos, list) else 1
            rec.write({
                'resultado': base64.b64encode(texto.encode('utf-8')),
                'resultado_nombre': 'resultado.json',
                'resultado_resumen': '%s registros descargados.' % cantidad,
            })
            convertidos += 1
        else:
            # Mensaje de error de una descarga fallida (o texto que no es JSON): al resumen.
            rec.write({'resultado_resumen': texto[:500]})
            errores += 1
    _logger.info('conexion_incomel 19.0.1.2.0: %s resultados convertidos a archivo, '
                 '%s mensajes de error movidos al resumen.', convertidos, errores)
