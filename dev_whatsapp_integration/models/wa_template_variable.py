from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WaTemplateVariable(models.Model):
    _name = 'wa.template.variable'
    _description = 'WhatsApp Template Variable'
    _order = 'component, position'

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
    button_id = fields.Many2one(
        'wa.template.button',
        string="URL Button",
        ondelete='cascade',
        help="Set for 'Button URL' variables — the URL button this variable belongs to.",
    )
    component = fields.Selection(
        selection=[
            ('header', 'Header'),
            ('body', 'Body'),
            ('button', 'Button URL'),
        ],
        required=True,
    )
    position = fields.Integer(required=True, string="Index")
    placeholder_display = fields.Char(
        string="Placeholder", compute='_compute_placeholder_display',
    )
    sample_value = fields.Char(string="Sample Value")
    model_id = fields.Many2one(
        'ir.model', related='template_id.model_id', store=True,
    )
    field_id = fields.Many2one(
        'ir.model.fields', string="Odoo Field",
        domain="[('model_id', '=', model_id)]",
    )
    default_value = fields.Char(string="Default Value")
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

    @api.constrains('position')
    def _check_position(self):
        for rec in self:
            if rec.position <= 0:
                raise UserError(_("Variable index must be greater than 0."))

    @api.depends('position', 'component')
    def _compute_placeholder_display(self):
        for rec in self:
            # Meta numbers the single header / per-button URL variable as {{1}};
            # only body variables use sequential positions.
            if rec.component in ('header', 'button'):
                rec.placeholder_display = '{{1}}'
            else:
                rec.placeholder_display = '{{%d}}' % rec.position if rec.position else ''
