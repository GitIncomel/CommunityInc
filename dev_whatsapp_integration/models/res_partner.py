import logging

from odoo import api, fields, models, _
from odoo.addons.mail.tools.discuss import Store

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    whatsapp_number = fields.Char(
        string="WhatsApp Number",
        help="E.164 format: +1234567890",
    )

    # -------------------------------------------------------------------------
    # CRON METHODS
    # -------------------------------------------------------------------------
    def _cron_format_wa_phones(self):
        """Search partners where phone is set but whatsapp_number is not.

        Try to format using the phonenumbers library to E.164 format.
        Gracefully handles cases where the phonenumbers library is not
        installed or the phone number is invalid.
        """
        try:
            import phonenumbers
        except ImportError:
            _logger.warning(
                'phonenumbers library is not installed. '
                'Skipping WhatsApp phone formatting cron.'
            )
            return

        partners = self.search([
            ('phone', '!=', False),
            ('whatsapp_number', '=', False),
        ])
        for partner in partners:
            try:
                parsed = phonenumbers.parse(partner.phone, None)
                if phonenumbers.is_valid_number(parsed):
                    partner.whatsapp_number = phonenumbers.format_number(
                        parsed,
                        phonenumbers.PhoneNumberFormat.E164,
                    )
            except phonenumbers.NumberParseException:
                _logger.debug(
                    'Could not parse phone number %r for partner %s (id=%s)',
                    partner.phone, partner.name, partner.id,
                )
            except Exception as e:
                _logger.debug(
                    'Unexpected error formatting phone for partner %s (id=%s): %s',
                    partner.name, partner.id, e,
                )
                
    def action_open_wa_chat(self):
        """Open the WhatsApp Discuss channel for this partner."""
        self.ensure_one()
        if not self.whatsapp_number:
            return False
            
        # Find the existing channel
        wp_channel = self.env['discuss.channel'].search([
            ('channel_type', '=', 'whatsapp'),
            ('wa_phone', '=', self.whatsapp_number),
        ], limit=1)
        
        if wp_channel:
            if self.env.user.partner_id.id not in wp_channel.channel_partner_ids.ids:
                wp_channel.sudo().add_members(partner_ids=[self.env.user.partner_id.id], post_joined_message=False)

            # Odoo 19: Use Store to open the chat window via bus notification
            Store(bus_channel=self.env.user).add(
                wp_channel,
                extra_fields={"open_chat_window": True},
            ).bus_send()

        else:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('No WhatsApp Chat'),
                    'message': _('No WhatsApp conversation found for %s.') % self.name,
                    'type': 'warning',
                    'sticky': False,
                }
            }
