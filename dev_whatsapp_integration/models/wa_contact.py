from odoo import api, fields, models


class WaContact(models.Model):
    _name = 'wa.contact'
    _description = 'WhatsApp Contact'
    _order = 'name'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    name = fields.Char(required=True)
    phone = fields.Char(required=True, index=True)
    email = fields.Char()
    group_ids = fields.Many2many(
        'wa.contact.group',
        'wa_contact_group_rel',
        'contact_id',
        'group_id',
    )
  
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
    )

    # -------------------------------------------------------------------------
    # CONSTRAINTS
    # -------------------------------------------------------------------------

    _unique_phone = models.Constraint(
        'unique(phone)',
        'This phone number is already registered.'
    )