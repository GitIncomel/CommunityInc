from datetime import timedelta

from markupsafe import Markup, escape
from odoo import api, fields, models, _
from odoo.addons.mail.tools.discuss import Store
from odoo.tools import html2plaintext
from odoo.tools.mimetypes import get_extension
import json
import re
import logging

_logger = logging.getLogger(__name__)


class DiscussChannel(models.Model):
    _inherit = 'discuss.channel'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    channel_type = fields.Selection(
        selection_add=[('whatsapp', 'WhatsApp')],
        ondelete={'whatsapp': 'cascade'},
    )
    wa_account_id = fields.Many2one(
        'wa.account',
        string="WhatsApp Account",
        domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)],
    )
    wa_phone = fields.Char(string="WhatsApp Phone")
    wa_partner_id = fields.Many2one(
        'res.partner',
        string="WhatsApp Partner",
    )
    wa_last_msg_at = fields.Datetime(string="Last Customer Message")
    wa_window_open = fields.Boolean(
        compute='_compute_wa_window',
        string="Window Open",
    )
    wa_window_expires = fields.Datetime(
        compute='_compute_wa_window',
        string="Window Expires",
    )

    # -- Assignment 
    wa_assigned_user_id = fields.Many2one(
        'res.users',
        string="Assigned To",
        help="The agent currently handling this conversation.",
    )
    wa_assigned_at = fields.Datetime(string="Assigned At")
    wa_priority = fields.Selection(
        [('0', 'Normal'), ('1', 'Important'), ('2', 'Urgent')],
        default='0',
        string="Priority",
    )
    wa_state = fields.Selection(
        [
            ('new', 'New'),
            ('assigned', 'Assigned'),
            ('in_progress', 'In Progress'),
            ('resolved', 'Resolved'),
        ],
        default='new',
        string="Chat Status",
    )

    # -------------------------------------------------------------------------
    # COMPUTE METHODS
    # -------------------------------------------------------------------------
    @api.depends('wa_last_msg_at')
    def _compute_wa_window(self):
        for record in self:
            if record.wa_last_msg_at and (
                fields.Datetime.now() - record.wa_last_msg_at
            ) < timedelta(hours=24):
                record.wa_window_open = True
                record.wa_window_expires = record.wa_last_msg_at + timedelta(hours=24)
            else:
                record.wa_window_open = False
                record.wa_window_expires = False

    # -------------------------------------------------------------------------
    # STORE / SERIALISATION
    # -------------------------------------------------------------------------
    def _to_store(self, store: Store, *args, **kwargs):
        """Inject WhatsApp window data into channel store payload."""
        super()._to_store(store, *args, **kwargs)
        for channel in self.filtered(lambda c: c.channel_type == 'whatsapp'):
            data = {
                'wa_window_open': channel.wa_window_open,
                'wa_window_expires': (
                    fields.Datetime.to_string(channel.wa_window_expires)
                    if channel.wa_window_expires else False
                ),
                'wa_last_msg_at': (
                    fields.Datetime.to_string(channel.wa_last_msg_at)
                    if channel.wa_last_msg_at else False
                ),
                'wa_assigned_user_id': channel.wa_assigned_user_id.id if channel.wa_assigned_user_id else False,
                'wa_state': channel.wa_state,
            }
            
            if hasattr(store, 'add_records_fields'):
                store.add_records_fields(channel, data)
            else:
                store.add(channel, data)

    # -------------------------------------------------------------------------
    # PUBLIC METHODS
    # -------------------------------------------------------------------------
    def wa_check_window(self):
        """Return the 24-hour messaging window status for this channel.

        Called from the Discuss JS client to refresh window expiration
        timing in the composer and thread header.
        """
        self.ensure_one()
        return {
            'active': self.wa_window_open,
            'expiry': (
                fields.Datetime.to_string(self.wa_window_expires)
                if self.wa_window_expires else False
            ),
            'last_msg_at': (
                fields.Datetime.to_string(self.wa_last_msg_at)
                if self.wa_last_msg_at else False
            ),
        }

    def wa_reactivate_window(self):
        """Re-activate the WhatsApp 24-hour window by updating the message timer."""
        for channel in self:
            if channel.channel_type == 'whatsapp':
                channel.wa_last_msg_at = fields.Datetime.now()
        return True

    def wa_send_template(self, template_id):
        """Send a WhatsApp template to the channel's recipient.
        Used by the Discuss composer's quick template picker.
        """
        self.ensure_one()
        template = self.env['wa.template'].browse(template_id)
        if not template.exists():
            return False
        
        # Resolve phone
        phone = self.wa_phone
        if not phone and self.wa_partner_id:
            phone = self.wa_partner_id.phone
        
        if not phone:
            return False

        # Send (no variables supported in this quick-send method)
        template.send_to_phone(
            phone,
            res_model=self._name,
            res_id=self.id,
        )
        
        # Reactivate window
        self.wa_reactivate_window()
        return True

    # -------------------------------------------------------------------------
    # ASSIGNMENT & TRANSFER
    # -------------------------------------------------------------------------
    def transfer_chat_to_user(self, new_user, note=''):
        """Transfer this WhatsApp chat to a new user.
        - Adds new user to channel members using Odoo methods
        - Updates assignment fields
        - Posts stylized notification
        - Thoroughly removes old user and the person who performed the transfer
        """
        self.ensure_one()
        if self.channel_type != 'whatsapp':
            return super().transfer_chat_to_user(new_user, note) if hasattr(super(), 'transfer_chat_to_user') else False

        old_user = self.wa_assigned_user_id
        if not new_user or new_user == old_user:
            return False

        # Add new user as channel member using the standard method to ensure bus notification
        # This makes the channel appear in the new user's Discuss sidebar immediately
        self.sudo().add_members(partner_ids=new_user.partner_id.ids, post_joined_message=False)

        # Update assignment fields
        self.sudo().write({
            'wa_assigned_user_id': new_user.id,
            'wa_assigned_at': fields.Datetime.now(),
            'wa_state': 'assigned',
        })

        # Post stylized transfer notification
        transfer_reason = f' — {note}' if note else ''
        old_name = old_user.name if old_user else _('Unassigned')
        html_body = Markup(
            '<div style="background-color: #e0f2fe; border: 1px solid #bae6fd; border-radius: 6px; '
            'padding: 10px 15px; margin: 5px 0; color: #0c4a6e;">'
            '<strong>🔄 Chat Transferred:</strong> '
            '%(old)s → <strong>%(new)s</strong>%(note)s'
            '</div>'
        ) % {
            'old': escape(old_name),
            'new': escape(new_user.name),
            'note': escape(transfer_reason)
        }

        self.with_context(mail_create_nosubscribe=True).message_post(
            body=html_body,
            message_type='notification',
            subtype_xmlid='mail.mt_note',
            author_id=self.env.ref('base.partner_root').id,  # OdooBot
        )

        # Partners to thoroughly remove: the old assigned user and the current transferor
        partners_to_remove = self.env['res.partner']
        if old_user and old_user.partner_id:
            partners_to_remove |= old_user.partner_id
        
        current_partner = self.env.user.partner_id
        if current_partner.id != new_user.partner_id.id:
            partners_to_remove |= current_partner

        for partner in partners_to_remove:
            if partner.id not in self.sudo().channel_partner_ids.ids:
                continue

            # 1. Attempt standard unfollow logic
            try:
                self.sudo()._action_unfollow(partner=partner)
            except Exception as e:
                _logger.warning("Could not unfollow partner %s from WhatsApp channel: %s", partner.name, e)

            # 2. Hard-delete any leftover membership rows to guarantee UI + visibility cleanup.
            try:
                self.env["discuss.channel.member"].sudo().search([
                    ("channel_id", "=", self.id),
                    ("partner_id", "=", partner.id),
                ]).unlink()
            except Exception as e:
                _logger.warning("Could not unlink leftover membership for %s: %s", partner.name, e)

            # 3. Final M2M sync removal
            try:
                self.with_context(mail_create_nosubscribe=True, mail_notrack=True).sudo().write({
                    "channel_partner_ids": [(3, partner.id)],
                })
            except Exception:
                pass

        return True

    # -------------------------------------------------------------------------
    # TRANSFER CHAT WIZARD
    # -------------------------------------------------------------------------
    def action_wa_open_transfer_wizard(self):
        """Open the WhatsApp Transfer Chat wizard."""
        self.ensure_one()
        return {
            'name': _('Transfer Chat'),
            'type': 'ir.actions.act_window',
            'res_model': 'wa.chat.transfer.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_channel_id': self.id,
                'default_current_user_id': (
                    self.wa_assigned_user_id.id or self.env.user.id
                ),
            },
        }

    # -------------------------------------------------------------------------
    # /lead SLASH COMMAND
    # -------------------------------------------------------------------------
    def execute_command_lead(self, **kwargs):
        """Create a CRM lead from the WhatsApp chat using the /lead command.

        Usage in chat: /lead Lead Title
        """
        body = kwargs.get('body', '').strip()
        _logger.info("Executing /lead command with body: %s", body)

        if body.startswith('/lead'):
            body = body[5:].strip()

        if self.channel_type != 'whatsapp':
            if hasattr(super(), 'execute_command_lead'):
                return super().execute_command_lead(**kwargs)
            return False

        # Identify the customer partner (not the current user)
        customer_partner = self.channel_partner_ids.filtered(
            lambda p: p.id != self.env.user.partner_id.id
        )
        if not customer_partner and self.wa_partner_id:
            customer_partner = self.wa_partner_id

        if not customer_partner:
            self.message_post(
                body=_('No customer found for this WhatsApp conversation.'),
                message_type='notification',
                subtype_xmlid='mail.mt_note',
            )
            return

        # Use the first customer found (singleton required for lead creation)
        partner = customer_partner[0]
        # Find or create UTM Source/Medium
        utm_source = self.env['utm.source'].search([('name', '=', 'WhatsApp')], limit=1)
        if not utm_source:
            utm_source = self.env['utm.source'].create({'name': 'WhatsApp'})

        utm_medium = self.env['utm.medium'].search([('name', '=', 'Chat')], limit=1)
        if not utm_medium:
            utm_medium = self.env['utm.medium'].create({'name': 'Chat'})

        # Create the lead
        lead_name = body if body else _('Lead from %s') % (partner.name or self.name)
        history_html, lead_attachments = self._wa_get_channel_history()
        lead = self.env['crm.lead'].create({
            'name': lead_name,
            'partner_id': partner.id,
            'type': 'lead',
            'description': history_html,
            'user_id': self.env.user.id,
            'source_id': utm_source.id,
            'medium_id': utm_medium.id,
        })
        # Link attachments to the lead so they load correctly
        if lead_attachments:
            lead_attachments.sudo().write({
                'res_model': 'crm.lead',
                'res_id': lead.id
            })


        html_body = Markup(
            '<div style="background-color:#dcfce7;border:1px solid #bbf7d0;'
            'border-radius:6px;padding:10px 15px;margin:5px 0;color:#166534;">'
            '<strong>Lead Created:</strong> %s'
            '</div>'
        ) % lead._get_html_link()

        self.message_post(
            body=html_body,
            message_type='comment',
            subtype_xmlid='mail.mt_note',
            is_internal=True,
        )
        return True

    def _attachment_to_html(self, attachment):

        if attachment.mimetype.startswith("image/"):
            return Markup(
                '<div style="margin: 10px 0;">'
                '<img src="/web/image/%s" alt="%s" style="max-width: 100%%; height: auto; border-radius: 8px; border: 1px solid #dee2e6;"/>'
                '</div>'
            ) % (
                attachment.id,
                attachment.name,
            )
        file_extension = get_extension(attachment.display_name)
        attachment_data = {
            "id": attachment.id,
            "access_token": attachment.generate_access_token()[0],
            "checksum": attachment.checksum,
            "extension": file_extension.lstrip("."),
            "mimetype": attachment.mimetype,
            "filename": attachment.display_name,
            "url": attachment.url,
        }
        return Markup(
            "<div data-embedded='file' data-oe-protected='true' contenteditable='false' data-embedded-props='%s'/>",
        ) % json.dumps({"fileData": attachment_data})

    def _wa_get_channel_history(self):
        """Build a plain-text conversation history for lead description."""
        self.ensure_one()
        parts = []
        lead_attachments = self.env['ir.attachment']
        previous_author = None
        exclude_patterns = [
            'Voice message failed',
            'Messaging Window Activated',
            'Lead Created',
            'Lead/Opportunity created',
            'Instagram message not sent',
            'Chat Transferred',
            'left the channel',
            'invited',
            'to the channel',
            'Template "',
            'Chat assigned',
            'Chat marked as',
            'Window expired',
        ]
        for message in self.message_ids.sorted('id'):
            if message.message_type == 'notification':
                continue
            body_html = message.body or ''
            body_text = html2plaintext(body_html).strip()
            
            # Collect attachments
            for attachment in message.attachment_ids:
                lead_attachments |= attachment
            
            if not body_text and not message.attachment_ids:
                continue
            if any(p.lower() in body_text.lower() for p in exclude_patterns):
                continue
            message_author = message.author_id.sudo()
            author_name = (
                message.author_id.name
                or message.email_from
                or _('System')
            )
            if previous_author != message_author:
                parts.append(Markup('<br/><strong>%s:</strong><br/>') % author_name)
            
            if body_text:
                parts.append(Markup('%s<br/>') % body_text)
            
            previous_author = message_author

            for attachment in message.attachment_ids:
                parts.append(Markup("%s<br/>") % self._attachment_to_html(attachment.sudo()))

        return Markup('').join(parts), lead_attachments
