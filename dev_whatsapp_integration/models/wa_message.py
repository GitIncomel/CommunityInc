import logging
from datetime import timedelta
from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class WaMessage(models.Model):
    _name = 'wa.message'
    _description = 'WhatsApp Message'
    _order = 'create_date desc'
    _rec_name = 'wamid'

    wamid = fields.Char(string="WhatsApp Message ID", index=True)
    account_id = fields.Many2one(
        'wa.account',
        required=True,
        ondelete='cascade',
        domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)],
    )
    direction = fields.Selection(
        [
            ('outbound', 'Outbound'),
            ('inbound', 'Inbound'),
        ],
        required=True,
    )
    phone = fields.Char(required=True, index=True)
    partner_id = fields.Many2one('res.partner')
    contact_id = fields.Many2one('wa.contact')
    template_id = fields.Many2one('wa.template')
    campaign_id = fields.Many2one('wa.campaign')
    channel_id = fields.Many2one('discuss.channel')
    message_type = fields.Selection(
        [
            ('template', 'Template'),
            ('text', 'Text'),
            ('image', 'Image'),
            ('video', 'Video'),
            ('audio', 'Audio'),
            ('document', 'Document'),
            ('sticker', 'Sticker'),
            ('location', 'Location'),
            ('contacts', 'Contacts'),
            ('interactive', 'Interactive'),
            ('reaction', 'Reaction'),
        ],
        default='text',
    )
    body = fields.Text()
    attachment_ids = fields.Many2many('ir.attachment', string="Attachments")
    status = fields.Selection(
        [
            ('queued', 'Queued'),
            ('sent', 'Sent'),
            ('delivered', 'Delivered'),
            ('read', 'Read'),
            ('failed', 'Failed'),
            ('received', 'Received'),
        ],
        default='queued',
    )
    sent_at = fields.Datetime()
    delivered_at = fields.Datetime()
    read_at = fields.Datetime()
    error_code = fields.Char()
    error_message = fields.Text()
    conversation_id = fields.Char(string="Conversation ID")
    conversation_category = fields.Selection(
        [
            ('marketing', 'Marketing'),
            ('utility', 'Utility'),
            ('authentication', 'Authentication'),
            ('service', 'Service'),
            ('referral_conversion', 'Referral Conversion'),
        ],
    )
    # is_billable = fields.Boolean()
    reply_to_wamid = fields.Char()
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
    )
    res_model_id = fields.Many2one('ir.model', string="Res Model")
    res_id = fields.Char(string="Res ID")

    # -------------------------------------------------------------------------
    # Cron methods
    # -------------------------------------------------------------------------

    @api.model
    def _cron_cleanup_media(self):
        """Remove ir.attachment records linked only to wa.message that are
        older than 7 days, in order to free up storage."""
        cutoff = fields.Datetime.now() - timedelta(days=7)
        old_messages = self.search([
            ('create_date', '<', cutoff),
            ('attachment_ids', '!=', False),
        ])
        if not old_messages:
            return

        attachment_ids = old_messages.mapped('attachment_ids')
        if not attachment_ids:
            return

        # Only unlink attachments that are exclusively referenced by
        # wa.message records (i.e. not used elsewhere).
        attachments_to_remove = self.env['ir.attachment']
        for attachment in attachment_ids:
            # Check if this attachment is referenced by other models via
            # res_model / res_id.  If res_model is set to something other
            # than wa.message we skip it.
            if attachment.res_model and attachment.res_model != 'wa.message':
                continue
            attachments_to_remove |= attachment

        if attachments_to_remove:
            _logger.info(
                "Cleaning up %d media attachment(s) older than 7 days.",
                len(attachments_to_remove),
            )
            attachments_to_remove.unlink()
