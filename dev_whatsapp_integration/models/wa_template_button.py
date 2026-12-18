from odoo import api, fields, models


class WaTemplateButton(models.Model):
    _name = 'wa.template.button'
    _description = 'WhatsApp Template Button'
    _rec_name = 'text'
    _order = 'sequence'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    template_id = fields.Many2one(
        'wa.template',
        ondelete='cascade',
    )
    carousel_card_id = fields.Many2one(
        'wa.template.carousel.card',
        ondelete='cascade',
    )
    sequence = fields.Integer(default=10)
    type = fields.Selection(
        selection=[
            ('quick_reply', 'Quick Reply'),
            ('url', 'URL'),
            ('phone_number', 'Phone Number'),
            ('copy_code', 'Copy Code'),
            ('flow', 'Flow'),
        ],
        required=True,
    )
    text = fields.Char(required=True, string="Button Text")
    url = fields.Char()
    phone_number = fields.Char()
    copy_code_example = fields.Char()
    flow_id = fields.Char(string="Flow ID")
    variable_ids = fields.One2many(
        'wa.template.variable',
        'button_id',
        string="Variables",
    )
    detail_display = fields.Char(
        string="Details", compute='_compute_detail_display',
    )
    company_id = fields.Many2one(
        'res.company', string="Company",
        compute='_compute_company_id', store=True, readonly=False,
    )

    # -------------------------------------------------------------------------
    # COMPUTE
    # -------------------------------------------------------------------------
    @api.depends('template_id.company_id', 'carousel_card_id.company_id')
    def _compute_company_id(self):
        for rec in self:
            if rec.template_id:
                rec.company_id = rec.template_id.company_id
            elif rec.carousel_card_id:
                rec.company_id = rec.carousel_card_id.company_id
            else:
                rec.company_id = rec.company_id or self.env.company

    @api.depends('type', 'url', 'phone_number', 'copy_code_example', 'flow_id')
    def _compute_detail_display(self):
        for btn in self:
            if btn.type == 'url' and btn.url:
                btn.detail_display = btn.url
            elif btn.type == 'phone_number' and btn.phone_number:
                btn.detail_display = btn.phone_number
            elif btn.type == 'copy_code' and btn.copy_code_example:
                btn.detail_display = btn.copy_code_example
            elif btn.type == 'flow' and btn.flow_id:
                btn.detail_display = btn.flow_id
            else:
                btn.detail_display = ''
