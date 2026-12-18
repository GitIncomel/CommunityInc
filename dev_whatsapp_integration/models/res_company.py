from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    wa_default_account_id = fields.Many2one(
        'wa.account',
        string="Default WhatsApp Account",
        domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)],
    )
