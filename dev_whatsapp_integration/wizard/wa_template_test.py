from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WaTemplateTestWizard(models.TransientModel):
    _name = 'wa.template.test.wizard'
    _description = 'Test WhatsApp Template'

    template_id = fields.Many2one('wa.template', string="Template", required=True,
                                   default=lambda self: self.env.context.get('default_template_id'))
    phone = fields.Char(string="Test Phone Number", required=True,
                        help="Phone number in E.164 format (e.g., +1234567890)")
    
    # LTO Support info
    template_type = fields.Selection(related='template_id.template_type')
    lto_has_expiration = fields.Boolean(related='template_id.lto_has_expiration')
    lto_expiration_time = fields.Datetime(related='template_id.lto_expiration_time', readonly=True)
    
    variable_ids = fields.One2many('wa.template.test.wizard.variable', 'wizard_id', string="Sample Values")

    @api.onchange('template_id')
    def _onchange_template_id(self):
        self.variable_ids = [(5, 0, 0)]
        if self.template_id:
            vals = []
            if self.template_id.variable_ids:
                for var in self.template_id.variable_ids:
                    vals.append((0, 0, {
                        'component': var.component,
                        'position': var.position,
                        # 'label': var.label or '',
                        'value': var.sample_value or '',
                    }))
            else:
                import re
                if self.template_id.body:
                    for pos in sorted(set(re.findall(r'\{\{(\d+)\}\}', self.template_id.body)), key=int):
                        vals.append((0, 0, {
                            'component': 'body',
                            'position': int(pos),
                            'value': '',
                        }))

            self.variable_ids = vals

    def action_send_test(self):
        self.ensure_one()
        if not self.phone:
            raise UserError(_("Please provide a test phone number."))

        variable_values = {}
        for var in self.variable_ids:
            comp = var.component or 'body'
            if comp not in variable_values:
                variable_values[comp] = {}
            variable_values[comp][var.position] = var.value or ''

        wa_message = self.template_id.send_to_phone(
            self.phone,
            variable_values=variable_values,
        )

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("WhatsApp Test"),
                'message': _("Test message sent to %s.", self.phone),
                'type': 'success',
                'sticky': False,
            },
        }


class WaTemplateTestWizardVariable(models.TransientModel):
    _name = 'wa.template.test.wizard.variable'
    _description = 'Test Template Wizard Variable'

    wizard_id = fields.Many2one('wa.template.test.wizard', ondelete='cascade')
    component = fields.Char()
    position = fields.Integer()
    label = fields.Char(string="Label", readonly=True)
    value = fields.Char(string="Value", required=True)
