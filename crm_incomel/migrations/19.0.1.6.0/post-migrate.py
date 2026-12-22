"""19.0.1.6.0: «Estado de la Venta» para las oportunidades que ya existen.

Las que ya tienen orden en Incomel pasan a «Confirmado»; el resto queda en «Borrador».
Idempotente: solo toca las que no tienen estado.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""UPDATE crm_lead
                     SET estado_venta = CASE WHEN COALESCE(remote_order_id, 0) > 0
                                             THEN 'confirmado' ELSE 'borrador' END
                   WHERE estado_venta IS NULL""")
    _logger.info('crm_incomel 19.0.1.6.0: estado de la venta asignado a %s oportunidades.',
                 cr.rowcount)
