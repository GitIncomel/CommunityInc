import logging
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import html2plaintext
import base64

_logger = logging.getLogger(__name__)


class MailMessage(models.Model):
    _inherit = 'mail.message'

    wa_message_id = fields.Many2one('wa.message', string="WhatsApp Message")
    wa_status = fields.Selection(related='wa_message_id.status', string="WA Status", store=False)

    @api.model_create_multi
    def create(self, vals_list):
        messages = super().create(vals_list)
        # Skip WhatsApp send when replaying chatbot history into Discuss
        if self.env.context.get('wa_skip_send'):
            return messages
        for message in messages:
            if not message.res_id or message.message_type == 'notification' or message.is_internal:
                continue
            # Check if this message is posted on a WhatsApp channel
            if message.model == 'discuss.channel' and message.res_id:
                channel = self.env['discuss.channel'].sudo().browse(message.res_id)
                if channel.exists() and channel.channel_type == 'whatsapp' and message.author_id:
                    # Only intercept messages from internal users (agents), not from the customer/bot
                    if message.author_id != channel.wa_partner_id:
                        self._send_whatsapp_message(message, channel)
        return messages

    def _send_whatsapp_message(self, message, channel):
        """Send message content via WhatsApp API when agent posts in WA channel."""
        account = channel.wa_account_id
        if not account:
            return

        phone = channel.wa_phone
        if not phone:
            return

        # Check 24h window
        if not channel.wa_window_open:
            # Don't raise error during create - just log
            _logger.warning(
                "WhatsApp 24h window closed for channel %s. "
                "Use a template message to re-engage.",
                channel.id,
            )
            return

        try:
            # Prepare message payload
            payload = {
                'messaging_product': 'whatsapp',
                'to': phone,
            }

            plain_body = html2plaintext(message.body or '').strip()

            # Handle attachments
            if message.attachment_ids:
                attachment = message.attachment_ids[0]
                media_type = self._get_wa_media_type(attachment.mimetype)
                if media_type:
                    # Upload media first
                    media_id = self._upload_media(account, attachment)
                    if media_id:
                        payload['type'] = media_type
                        payload[media_type] = {'id': media_id}
                        
                        # Use html2plaintext to ensure a clean caption, avoiding blank messages
                        if plain_body and media_type in ('image', 'video', 'document'):
                            payload[media_type]['caption'] = plain_body
                    else:
                        # Fallback to text if upload fails
                        if not plain_body:
                            return
                        payload['type'] = 'text'
                        payload['text'] = {'body': plain_body}
            else:
                # Text message
                if not plain_body:
                    return
                payload['type'] = 'text'
                payload['text'] = {'body': plain_body}

            # Send via API
            endpoint = f"/{account.phone_number_id}/messages"
            result = account._api_call(endpoint, method='POST', json_data=payload)

            # Create wa.message record
            model = self.env['ir.model'].sudo().search([('model', '=', 'discuss.channel')], limit=1)
            wamid = result.get('messages', [{}])[0].get('id', '')
            wa_msg = self.env['wa.message'].sudo().create({
                'wamid': wamid,
                'account_id': account.id,
                'direction': 'outbound',
                'phone': phone,
                'partner_id': channel.wa_partner_id.id if channel.wa_partner_id else False,
                'channel_id': channel.id,
                'res_model_id': model.id if model else False,
                'res_id': str(channel.id),
                'message_type': payload.get('type', 'text'),
                'body': plain_body,
                'attachment_ids': [(6, 0, message.attachment_ids.ids)],
                'status': 'sent',
                'sent_at': fields.Datetime.now(),
                'company_id': account.company_id.id,
            })

            # Link wa_message to mail.message
            message.sudo().write({'wa_message_id': wa_msg.id})

        except Exception as e:
            _logger.exception("Failed to send WhatsApp message from channel %s: %s", channel.id, e)

    def _get_wa_media_type(self, mimetype):
        """Map MIME type to WhatsApp media type."""
        if not mimetype:
            return None
        if mimetype.startswith('image/'):
            return 'image'
        if mimetype.startswith('video/'):
            return 'video'
        if mimetype.startswith('audio/'):
            return 'audio'
        if mimetype in ('application/pdf', 'application/msword',
                        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                        'application/vnd.ms-excel',
                        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        'text/plain', 'text/csv'):
            return 'document'
        if mimetype == 'image/webp':
            return 'sticker'
        return 'document'

    def _upload_media(self, account, attachment):
        """Upload attachment to WhatsApp and return media_id."""
        try:
            
            file_data = base64.b64decode(attachment.datas)
            endpoint = f"/{account.phone_number_id}/media"
            files = {
                'file': (attachment.name or 'file', file_data, attachment.mimetype or 'application/octet-stream'),
                'messaging_product': (None, 'whatsapp'),
                'type': (None, attachment.mimetype or 'application/octet-stream'),
            }
            result = account._api_call(endpoint, method='POST', files=files)
            return result.get('id')
        except Exception as e:
            _logger.exception("Failed to upload media: %s", e)
            return None
