from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WaTemplateCarouselCard(models.Model):
    _name = 'wa.template.carousel.card'
    _description = 'WhatsApp Template Carousel Card'
    _order = 'sequence'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    template_id = fields.Many2one(
        'wa.template',
        ondelete='cascade',
        required=True,
    )
    sequence = fields.Integer(default=10)
    header_attachment_ids = fields.Many2many(
        'ir.attachment',
        'wa_template_carousel_card_attachment_rel',
        'card_id',
        'attachment_id',
        string="Header Attachments",
        required=True,
    )
    body = fields.Text(size=160, required=True)
    variable_ids = fields.One2many(
        'wa.template.variable',
        'carousel_card_id',
    )
    button_ids = fields.One2many(
        'wa.template.button',
        'carousel_card_id',
    )
    company_id = fields.Many2one(
        'res.company', related='template_id.company_id', store=True,
    )

    # -------------------------------------------------------------------------
    # CONSTRAINTS
    # -------------------------------------------------------------------------
    @api.constrains('header_attachment_ids')
    def _check_header_attachment_size(self):
        for record in self:
            if len(record.header_attachment_ids) != 1:
                raise UserError(_("Each carousel card must have exactly one header attachment."))
