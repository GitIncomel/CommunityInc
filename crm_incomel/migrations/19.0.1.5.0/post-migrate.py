"""19.0.1.5.0: asigna «Número de lead» a las oportunidades que ya existen.

Orden: por fecha de creación e id (la más antigua recibe el número más bajo), incluyendo
archivadas y perdidas. Idempotente: solo toca las que no tienen número.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    secuencia = env['ir.sequence'].sudo()
    cr.execute("""SELECT id FROM crm_lead
                   WHERE numero_lead IS NULL OR numero_lead = ''
                   ORDER BY create_date, id""")
    ids = [r[0] for r in cr.fetchall()]
    for lead_id in ids:
        numero = secuencia.next_by_code('crm.lead.incomel')
        cr.execute('UPDATE crm_lead SET numero_lead = %s WHERE id = %s', (numero, lead_id))
    _logger.info('crm_incomel 19.0.1.5.0: %s oportunidades con número de lead asignado.', len(ids))
