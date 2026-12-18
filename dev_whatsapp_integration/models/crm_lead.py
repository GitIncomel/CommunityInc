# -*- coding: utf-8 -*-

from odoo import models, fields, _
from odoo.addons.mail.tools.discuss import Store

class CRMLead(models.Model):
    _inherit = 'crm.lead'

    def action_open_wa_chat(self):
        self.ensure_one()

        # Find the WhatsApp channel linked to this lead's partner
        wa_channel = self.env['discuss.channel'].search([
            ('channel_type', '=', 'whatsapp'),
            ('wa_partner_id', '=', self.partner_id.id),
        ], limit=1)
        
        if wa_channel:
            # Ensure the current user is a member so they can see/access it
            if self.env.user.partner_id.id not in wa_channel.channel_partner_ids.ids:
                wa_channel.sudo().add_members(partner_ids=[self.env.user.partner_id.id], post_joined_message=False)

            # Odoo 19: Use Store to open the chat window via bus notification
            Store(bus_channel=self.env.user).add(
                wa_channel,
                extra_fields={"open_chat_window": True},
            ).bus_send()
            
        else:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('No WhatsApp Chat'),
                    'message': _('No Whatsapp conversation found for %s.') % self.name,
                    'type': 'warning',
                    'sticky': False,
                }
            }
