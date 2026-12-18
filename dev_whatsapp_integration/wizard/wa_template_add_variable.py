from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WaTemplateAddVariableWizard(models.TransientModel):
    _name = 'wa.template.add.variable.wizard'
    _description = 'Insert Template Variable'

    template_id = fields.Many2one(
        'wa.template', string="Template", required=True,
        default=lambda self: self.env.context.get('default_template_id'),
    )
    model_id = fields.Many2one(
        'ir.model', string="Target Model",
        related='template_id.model_id', readonly=True,
    )
    component = fields.Selection(
        selection=[
            ('header', 'Header'),
            ('body', 'Body'),
            ('button', 'Button URL'),
        ],
        default='body', required=True,
    )
    button_id = fields.Many2one(
        'wa.template.button', string="URL Button",
        domain="['&', ('type', '=', 'url'), '|', ('template_id', '=', template_id), ('carousel_card_id.template_id', '=', template_id)]",
        help="The URL button this variable applies to (template-level or a carousel card).",
    )
    field_id = fields.Many2one(
        'ir.model.fields', string="Field", required=True,
        domain="[('model_id', '=', model_id)]",
    )
    sample_value = fields.Char(string="Sample Value")

    def action_add(self):
        self.ensure_one()
        template = self.template_id
        if not template:
            raise UserError(_("No template specified."))

        # -- Validation per component (Meta allows a single variable in a text
        #    header and a single variable per URL button) --
        if self.component == 'header':
            if template.header_type != 'text':
                raise UserError(_("Header variables are only supported for a Text header."))
            if template.variable_ids.filtered(lambda v: v.component == 'header'):
                raise UserError(_("A header can contain only one variable."))
        elif self.component == 'button':
            if not self.button_id:
                raise UserError(_("Please select the URL button for this variable."))
            if self.button_id.type != 'url':
                raise UserError(_("Only URL buttons support variables."))
            if self.button_id.variable_ids.filtered(lambda v: v.component == 'button'):
                raise UserError(_("This URL button already has a variable."))

        # A URL-button variable lives on the same record as its button:
        # template-level buttons store on the template, carousel-card buttons
        # store on the card. Header/body variables are always template-level.
        card = self.button_id.carousel_card_id if self.component == 'button' else False

        # Calculate next position within the owning scope/component
        if card:
            existing = card.variable_ids.filtered(lambda v: v.component == 'button')
        else:
            existing = template.variable_ids.filtered(
                lambda v: v.component == self.component
            )
        next_position = max(existing.mapped('position'), default=0) + 1

        # Create the variable record
        var_vals = {
            'component': self.component,
            'position': next_position,
            'field_id': self.field_id.id,
            'sample_value': self.sample_value,
        }
        if self.component == 'button':
            var_vals['button_id'] = self.button_id.id
        if card:
            var_vals['carousel_card_id'] = card.id
        else:
            var_vals['template_id'] = template.id
        self.env['wa.template.variable'].create(var_vals)

        # Append placeholder to the appropriate text field. Meta numbers the
        # header and per-button URL variable as {{1}}; body variables are
        # numbered sequentially.
        if self.component == 'body':
            template.body = (template.body or '') + ' {{%d}}' % next_position
        elif self.component == 'header':
            template.header_text = (template.header_text or '') + ' {{1}}'
        elif self.component == 'button':
            self.button_id.url = (self.button_id.url or '') + '{{1}}'

        return {'type': 'ir.actions.act_window_close'}
