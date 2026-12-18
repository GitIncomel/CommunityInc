from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    wa_default_account_id = fields.Many2one(
        'wa.account',
        related='company_id.wa_default_account_id',
        readonly=False,
        string="Default WhatsApp Account",
        domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)],
    )
