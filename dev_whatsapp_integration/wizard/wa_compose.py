from odoo import api, fields, models, _
from odoo.exceptions import UserError
from markupsafe import Markup


class WaComposeWizard(models.TransientModel):
    _name = 'wa.compose.wizard'
    _description = 'WhatsApp Compose Template'

    channel_id = fields.Many2one('discuss.channel', string="Channel",
                                  default=lambda self: self.env.context.get('default_channel_id'))
    account_id = fields.Many2one('wa.account', string="WhatsApp Account",
                                  compute='_compute_account_id',
                                  domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)])
    template_id = fields.Many2one('wa.template', string="Template", required=True,
                                   domain="[('state', '=', 'approved'), ('account_id', '=', account_id)]")
    variable_ids = fields.One2many('wa.compose.wizard.variable', 'wizard_id', string="Variables")

    @api.depends('channel_id')
    def _compute_account_id(self):
        for rec in self:
            rec.account_id = rec.channel_id.wa_account_id.id if rec.channel_id else False

    @api.onchange('template_id')
    def _onchange_template_id(self):
        self.variable_ids = [(5, 0, 0)]
        if self.template_id:
            vals = []
            partner = self.channel_id.wa_partner_id if self.channel_id else False
            for var in self.template_id.variable_ids:
                val = {
                    'component': var.component,
                    'position': var.position,
                    'value': var.sample_value or '',
                }
                if var.field_id and partner:
                    try:
                        value = partner.mapped(var.field_id.name)
                        if value:
                            val['value'] = str(value[0]) if isinstance(value, list) else str(value)
                    except Exception:
                        pass
                vals.append((0, 0, val))
            self.variable_ids = vals

    def action_send(self):
        self.ensure_one()
        if not self.channel_id:
            raise UserError(_("No channel specified."))

        phone = self.channel_id.wa_phone
        if not phone:
            raise UserError(_("No WhatsApp phone number on this channel."))

        variable_values = {}
        for var in self.variable_ids:
            comp = var.component or 'body'
            if comp not in variable_values:
                variable_values[comp] = {}
            variable_values[comp][var.position] = var.value or ''

        wa_message = self.template_id.send_to_phone(
            phone,
            variable_values=variable_values,
            res_model=self.channel_id._name,
            res_id=self.channel_id.id,
        )

        # Post template notification in channel
        if wa_message and self.channel_id:
            body = Markup("Template <b>%s</b> sent.", self.template_id.display_name or self.template_id.name)
            self.channel_id.message_post(
                body=body,
                message_type='notification',
                subtype_xmlid='mail.mt_note',
            )

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("WhatsApp"),
                'message': _("Template sent successfully."),
                'type': 'success',
                'sticky': False,
            },
        }


class WaComposeWizardVariable(models.TransientModel):
    _name = 'wa.compose.wizard.variable'
    _description = 'Compose Wizard Variable'

    wizard_id = fields.Many2one('wa.compose.wizard', ondelete='cascade')
    component = fields.Char()
    position = fields.Integer()
    label = fields.Char(string="Label", readonly=True)
    value = fields.Char(string="Value", required=True)
