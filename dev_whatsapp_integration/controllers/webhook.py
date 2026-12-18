import json
import logging
import hmac
import hashlib
import phonenumbers
import requests
import base64
from odoo import http, fields, SUPERUSER_ID, _
from odoo.http import request, Response
from odoo.tools import html2plaintext

_logger = logging.getLogger(__name__)


class WaWebhookController(http.Controller):

    @http.route('/whatsapp/webhook',
                type='http', auth='none', methods=['GET'], csrf=False)
    def verify(self, **kw):
        """Webhook verification handshake from Meta."""
        mode = kw.get('hub.mode')
        token = kw.get('hub.verify_token')
        challenge = kw.get('hub.challenge')

        if mode != 'subscribe':
            self._create_log({
                'direction': 'verify',
                'http_method': 'GET',
                'payload': json.dumps(kw),
                'headers': json.dumps(self._get_request_headers()),
                'ip_address': request.httprequest.remote_addr,
                'status_code': 403,
                'state': 'error',
                'error': 'Invalid mode: %s' % mode,
            })

            return Response('Invalid mode', status=403)

        # Match verify token against all active accounts
        account = request.env['wa.account'].sudo().search([
            ('webhook_verify_token', '=', token),
        ], limit=1)

        if not account:
            _logger.warning("Webhook verify: no account found for token")
            self._create_log({
                'direction': 'verify',
                'http_method': 'GET',
                'payload': json.dumps(kw),
                'headers': json.dumps(self._get_request_headers()),
                'ip_address': request.httprequest.remote_addr,
                'status_code': 403,
                'state': 'error',
                'error': 'No account found for verify token',
            })

            return Response('Token mismatch', status=403)

        _logger.info("Webhook verified for account %s (id=%s)", account.name, account.id)
        self._create_log({
            'account_id': account.id,
            'direction': 'verify',
            'http_method': 'GET',
            'payload': json.dumps(kw),
            'headers': json.dumps(self._get_request_headers()),
            'ip_address': request.httprequest.remote_addr,
            'status_code': 200,
            'response': challenge,
            'state': 'success',
        })
        return Response(challenge, status=200)

    @http.route('/whatsapp/webhook',
                type='http', auth='none', methods=['POST'], csrf=False)
    def receive(self, **kw):
        """Process incoming webhook events from Meta."""
        log_vals = {
            'direction': 'incoming',
            'http_method': 'POST',
            'ip_address': request.httprequest.remote_addr,
            'headers': json.dumps(self._get_request_headers()),
        }
        try:
            body = request.httprequest.data
            
            if not body:
                log_vals.update(status_code=400, state='error', error='Empty body')
                self._create_log(log_vals)
                return Response('Empty body', status=400)

            data = json.loads(body)
            log_vals['payload'] = json.dumps(data)
        except (json.JSONDecodeError, Exception) as e:
            _logger.error("Webhook parse error: %s", e)
            log_vals.update(
                status_code=400, state='error',
                error='Invalid JSON: %s' % e,
                payload=body.decode('utf-8', errors='replace') if body else '',
            )
            self._create_log(log_vals)
            return Response('Invalid JSON', status=400)

        # Respond immediately - Meta requires < 5s response
        try:
            account = self._resolve_account(data)
            if not account:
                _logger.warning("Webhook: could not resolve account from payload")
                log_vals.update(
                    status_code=200, state='error',
                    error='Could not resolve account from payload',
                )
                self._create_log(log_vals)
                return Response('OK', status=200)
            log_vals['account_id'] = account.id
            # Verify webhook signature (X-Hub-Signature-256)
            if not self._verify_signature(account, body):
                _logger.warning(
                    "Webhook: invalid signature for account %s (id=%s)",
                    account.name, account.id)
                log_vals.update(status_code=403, state='error', error='Invalid signature')
                self._create_log(log_vals)
                return Response('Invalid signature', status=403)

            self._process_webhook(account, data)
            log_vals.update(status_code=200, state='success', response='OK')
        except Exception as e:
            _logger.exception("Webhook processing error: %s", e)
            log_vals.update(status_code=200, state='error', error=str(e))
        self._create_log(log_vals)
        return Response('OK', status=200)

    def _get_request_headers(self):
        """Return a sanitized dict of request headers for logging."""
        headers = dict(request.httprequest.headers)
        # Mask sensitive headers
        for key in ('Authorization', 'X-Hub-Signature-256'):
            if key in headers:
                headers[key] = headers[key][:12] + '***'
        return headers

    def _create_log(self, vals):
        """Create a webhook log entry."""
        try:
            request.env['wa.webhook.log'].sudo().create(vals)
        except Exception as e:
            _logger.warning("Failed to create webhook log: %s", e)


    def _resolve_account(self, data):
        """Identify the wa.account from the incoming webhook payload.

        Meta payloads include phone_number_id in metadata and the WABA ID
        as the entry id.  We try phone_number_id first (most specific),
        then fall back to WABA ID.
        """
        Account = request.env['wa.account'].sudo()

        for entry in data.get('entry', []):
            # Try phone_number_id from metadata inside changes
            for change in entry.get('changes', []):
                phone_number_id = change.get('value', {}).get(
                    'metadata', {}).get('phone_number_id')
                if phone_number_id:
                    account = Account.search([
                        ('state', '=', 'connected'),
                        ('phone_number_id', '=', phone_number_id),
                    ], limit=1)
                    if account:
                        return account
        return Account

    def _verify_signature(self, account, raw_body):
        """Verify the X-Hub-Signature-256 header using the app secret.

        Meta signs every webhook payload with HMAC-SHA256.  If the account
        has an ``app_secret`` configured we verify; otherwise we skip (for
        backwards compatibility during initial setup).
        """
        app_secret = account.app_secret
        if not app_secret:
            # No secret configured — skip verification (log once)
            return True
        signature_header = request.httprequest.headers.get(
            'X-Hub-Signature-256', '')
        if not signature_header.startswith('sha256='):
            return False
        expected_sig = signature_header[7:]
        computed_sig = hmac.new(
            app_secret.encode('utf-8'),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(computed_sig, expected_sig)

    def _process_webhook(self, account, data):
        """Route webhook events to appropriate handlers."""
        entry_list = data.get('entry', [])
        for entry in entry_list:
            changes = entry.get('changes', [])
            for change in changes:
                value = change.get('value', {})
                field = change.get('field', '')
                if field == 'message_template_status_update':
                    self._handle_template_status(account, value)
                    continue

                # Incoming messages
                messages = value.get('messages', [])
                metadata = value.get('metadata', {})
                contacts = value.get('contacts', [])
                for msg in messages:
                    contact_info = contacts[0] if contacts else {}
                    self._handle_incoming_message(account, msg, metadata, contact_info)

                # Status updates
                statuses = value.get('statuses', [])
                for status in statuses:
                    self._handle_status_update(account, status)

    def _handle_incoming_message(self, account, msg, metadata, contact_info):
        """Process an incoming WhatsApp message."""
        try:
            phone = msg.get('from', '')
            wamid = msg.get('id', '')
            msg_type = msg.get('type', 'text')
            timestamp = msg.get('timestamp', '')
            profile_name = contact_info.get('profile', {}).get('name', phone)

            if not phone:
                return

            # Format phone to E.164
            if not phone.startswith('+'):
                phone = '+' + phone

            # Use the bot user's environment so discuss.channel.create() has a valid user
            bot_user = account.bot_user_id or request.env.ref('base.user_admin')
            env = request.env(user=bot_user.id)
            Partner = env['res.partner'].sudo()
            Channel = env['discuss.channel'].sudo()
            WaMessage = env['wa.message'].sudo()

            # Find or create partner
            partner = Partner.search([
                '|',
                ('whatsapp_number', '=', phone),
                ('phone', 'like', phone[-10:]),
            ], limit=1)
            
            if not partner:
                partner = Partner.create(
                    self._prepare_partner_vals(env, phone, profile_name)
                )

            # Find or create discuss channel
            channel = Channel.search([
                ('channel_type', '=', 'whatsapp'),
                ('wa_account_id', '=', account.id),
                ('wa_phone', '=', phone),
            ], limit=1)
            if not channel:
                vals = {
                    'name': f"{partner.name or phone}({account.name})",
                    'channel_type': 'whatsapp',
                    'wa_account_id': account.id,
                    'wa_phone': phone,
                    'wa_partner_id': partner.id,
                    'wa_assigned_user_id': account.bot_user_id.id,
                    'wa_state': 'assigned',
                    'wa_assigned_at': fields.Datetime.now(),
                }
                channel = Channel.create(vals)
                # Add members: bot user (default) + extra members from account
                member_partners = Partner.browse()
                if account.bot_user_id:
                    member_partners |= account.bot_user_id.partner_id
                if account.sudo().member_ids:
                    member_partners |= account.sudo().member_ids.mapped('partner_id')
                # channel.add_members(partner_ids=account.bot_user_id.partner_id.ids)
                if partner:
                    member_partners |= partner
                if member_partners:
                    channel.add_members(partner_ids=member_partners.ids)
                    # channel.add_members(partner_ids=partner.ids)

            # Update window
            channel.write({'wa_last_msg_at': fields.Datetime.now()})

            # Extract message content
            body = ''
            attachment_ids = []
            if msg_type == 'text':
                body = msg.get('text', {}).get('body', '')
            elif msg_type in ('image', 'video', 'audio', 'document', 'sticker'):
                media_data = msg.get(msg_type, {})
                media_id = media_data.get('id')
                caption = media_data.get('caption', '')
                body = caption or ''
                if media_id:
                    attachment = self._download_media(account, media_id, media_data)
                    if attachment:
                        attachment_ids = [attachment.id]
            elif msg_type == 'interactive':
                interactive = msg.get('interactive', {})
                itype = interactive.get('type', '')
                if itype == 'button_reply':
                    reply = interactive.get('button_reply', {})
                    body = reply.get('title', '') or reply.get('id', '[Button Reply]')
                elif itype == 'list_reply':
                    reply = interactive.get('list_reply', {})
                    body = reply.get('title', '') or reply.get('id', '[List Reply]')
                else:
                    body = '[Interactive]'
            elif msg_type == 'location':
                loc = msg.get('location', {})
                body = f"Location: {loc.get('name', '')} ({loc.get('latitude')}, {loc.get('longitude')})"
            elif msg_type == 'contacts':
                body = '[Contact shared]'
            elif msg_type == 'reaction':
                body = msg.get('reaction', {}).get('emoji', '')
            elif msg_type == 'button':
                body = msg.get('button', {}).get('text', '[Button]')
            else:
                body = f'[{msg_type}]'

            # Deduplicate: skip if wamid already exists
            if wamid and WaMessage.search_count([('wamid', '=', wamid)]):
                _logger.debug("Skipping duplicate message wamid=%s", wamid)
                return

            # Create wa.message record
            model = env['ir.model'].sudo().search([('model', '=', 'discuss.channel')], limit=1)
            wa_msg = WaMessage.create({
                'wamid': wamid,
                'account_id': account.id,
                'direction': 'inbound',
                'phone': phone,
                'partner_id': partner.id if partner else False,
                'channel_id': channel.id,
                'res_model_id': model.id if model else False,
                'res_id': str(channel.id),
                'message_type': msg_type if msg_type in dict(WaMessage._fields['message_type'].selection) else 'text',
                'body': body,
                'status': 'received',
                'attachment_ids': [(6, 0, attachment_ids)],
                'company_id': account.company_id.id,
                'reply_to_wamid': msg.get('context', {}).get('id', ''),
            })

            # Post to discuss channel
            plain_body = html2plaintext(body).strip()
            
            channel.with_context(
                mail_create_nosubscribe=True,
                wa_skip_send=True,
            ).message_post(
                body=body,
                message_type='comment',
                subtype_xmlid='mail.mt_comment',
                author_id=partner.id if partner else False,
                attachment_ids=attachment_ids,
            )

            # --- Incoming Notification ---
            # Notify the assigned user and all account members
            notification_title = profile_name
            notification_message = plain_body if plain_body else _('Sent an attachment')
            if len(notification_message) > 100:
                notification_message = notification_message[:100] + '...'

            target_partners = env['res.partner'].sudo()
            if channel.wa_assigned_user_id:
                target_partners |= channel.wa_assigned_user_id.partner_id
            if account.sudo().member_ids:
                target_partners |= account.sudo().member_ids.mapped('partner_id')
                
            for target_partner in target_partners:
                env['bus.bus'].sudo()._sendone(
                    target_partner,
                    'simple_notification',
                    {
                        'type': 'info',
                        'title': notification_title,
                        'message': notification_message,
                        'sticky': False,
                    }
                )

        except Exception as e:
            _logger.exception("Error handling incoming message: %s", e)

    def _prepare_partner_vals(self, env, phone, profile_name):
        """Build enriched partner values from the phone number.

        Uses the phonenumbers library to extract country, format the
        number for phone fields, and sets sensible defaults.
        """
        vals = {
            'name': profile_name,
            'whatsapp_number': phone,
            'phone': phone,
            'company_type': 'person',
        }

        try:
            parsed = phonenumbers.parse(phone, None)
            if not phonenumbers.is_valid_number(parsed):
                return vals

            # -- Formatted numbers --
            vals['phone'] = phonenumbers.format_number(
                parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL,
            )
            # vals['mobile'] = phonenumbers.format_number(
            #     parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL,
            # )

            # -- Country detection --
            region_code = phonenumbers.region_code_for_number(parsed)  # e.g. "IN", "US"
            if region_code:
                country = env['res.country'].sudo().search(
                    [('code', '=', region_code.upper())], limit=1,
                )
                if country:
                    vals['country_id'] = country.id

                    # Try to set language from country
                    lang_map = self._get_country_lang_map()
                    lang_code = lang_map.get(region_code.upper())
                    if lang_code:
                        # Verify the language is installed
                        installed = env['res.lang'].sudo().search(
                            [('code', '=', lang_code), ('active', '=', True)], limit=1,
                        )
                        if installed:
                            vals['lang'] = lang_code

        except ImportError:
            _logger.debug("phonenumbers library not available, skipping partner enrichment")
        except Exception as e:
            _logger.debug("Partner enrichment error for %s: %s", phone, e)

        return vals

    @staticmethod
    def _get_country_lang_map():
        """Map ISO country codes to Odoo lang codes for common locales."""
        return {
            'IN': 'hi_IN', 'US': 'en_US', 'GB': 'en_GB', 'BR': 'pt_BR',
            'MX': 'es_MX', 'ES': 'es_ES', 'FR': 'fr_FR', 'DE': 'de_DE',
            'IT': 'it_IT', 'PT': 'pt_PT', 'AR': 'es_AR', 'CO': 'es_CO',
            'CL': 'es_CL', 'PE': 'es_PE', 'SA': 'ar_SA', 'AE': 'ar_AE',
            'EG': 'ar_EG', 'TR': 'tr_TR', 'ID': 'id_ID', 'TH': 'th_TH',
            'VN': 'vi_VN', 'JP': 'ja_JP', 'KR': 'ko_KR', 'CN': 'zh_CN',
            'TW': 'zh_TW', 'RU': 'ru_RU', 'PL': 'pl_PL', 'NL': 'nl_NL',
            'BE': 'nl_BE', 'SE': 'sv_SE', 'NO': 'nb_NO', 'DK': 'da_DK',
            'FI': 'fi_FI', 'RO': 'ro_RO', 'HU': 'hu_HU', 'CZ': 'cs_CZ',
            'SK': 'sk_SK', 'BG': 'bg_BG', 'HR': 'hr_HR', 'RS': 'sr_RS',
            'UA': 'uk_UA', 'GR': 'el_GR', 'IL': 'he_IL', 'NG': 'en_US',
            'KE': 'en_US', 'ZA': 'en_ZA', 'PH': 'en_US', 'MY': 'ms_MY',
            'SG': 'en_US', 'AU': 'en_AU', 'NZ': 'en_NZ', 'CA': 'en_CA',
            'IE': 'en_GB',
        }

    def _handle_status_update(self, account, status_data):
        """Update message status from webhook."""
        try:
            wamid = status_data.get('id', '')
            new_status = status_data.get('status', '')

            if not wamid or not new_status:
                return

            env = request.env
            WaMessage = env['wa.message'].sudo()

            wa_msg = WaMessage.search([('wamid', '=', wamid)], limit=1)
            if not wa_msg:
                return

            vals = {}
            now = fields.Datetime.now()

            if new_status == 'sent' and wa_msg.status in ('queued',):
                vals['status'] = 'sent'
                vals['sent_at'] = now
            elif new_status == 'delivered' and wa_msg.status in ('queued', 'sent'):
                vals['status'] = 'delivered'
                vals['delivered_at'] = now
            elif new_status == 'read' and wa_msg.status in ('queued', 'sent', 'delivered'):
                vals['status'] = 'read'
                vals['read_at'] = now
            elif new_status == 'failed':
                vals['status'] = 'failed'
                errors = status_data.get('errors', [])
                if errors:
                    vals['error_code'] = str(errors[0].get('code', ''))
                    vals['error_message'] = errors[0].get('title', '') or errors[0].get('message', '')

            # Conversation/pricing info
            conversation = status_data.get('conversation', {})
            if conversation:
                vals['conversation_id'] = conversation.get('id', '')
                origin = conversation.get('origin', {})
                if origin:
                    vals['conversation_category'] = origin.get('type', '')

            # pricing = status_data.get('pricing', {})
            # if pricing:
            #     vals['is_billable'] = pricing.get('billable', False)

            if vals:
                wa_msg.write(vals)

            # Also update campaign recipient if applicable
            if wa_msg.campaign_id:
                recipient = env['wa.campaign.recipient'].sudo().search([
                    ('wamid', '=', wamid),
                    ('campaign_id', '=', wa_msg.campaign_id.id),
                ], limit=1)
                if recipient:
                    rec_vals = {}
                    if 'status' in vals:
                        rec_vals['status'] = vals['status']
                    if 'delivered_at' in vals:
                        rec_vals['delivered_at'] = vals['delivered_at']
                    if 'read_at' in vals:
                        rec_vals['read_at'] = vals['read_at']
                    if 'error_message' in vals:
                        rec_vals['error_message'] = vals.get('error_message', '')
                    if rec_vals:
                        recipient.write(rec_vals)

        except Exception as e:
            _logger.exception("Error handling status update: %s", e)

    def _handle_template_status(self, account, value):
        """Handle template status change notification."""
        try:
            meta_id = str(value.get('message_template_id', ''))
            new_status = value.get('event', '').lower()
            reason = value.get('reason', '')

            if not meta_id:
                return

            template = request.env['wa.template'].sudo().search([
                ('meta_id', '=', meta_id),
                ('account_id', '=', account.id),
            ], limit=1)

            if template:
                state_map = {
                    'approved': 'approved',
                    'rejected': 'rejected',
                    'pending': 'pending',
                    'paused': 'paused',
                    'disabled': 'disabled',
                    'flagged': 'flagged',
                }
                new_state = state_map.get(new_status)
                if new_state:
                    vals = {'state': new_state}
                    if new_state == 'rejected' and reason:
                        vals['reject_reason'] = reason
                    template.write(vals)

        except Exception as e:
            _logger.exception("Error handling template status: %s", e)

    def _download_media(self, account, media_id, media_data):
        """Download media from WhatsApp and create ir.attachment."""
        try:
            # Step 1: Get media URL
            result = account._api_call(media_id)
            media_url = result.get('url')
            mime_type = result.get('mime_type', media_data.get('mime_type', 'application/octet-stream'))

            if not media_url:
                return None

            # Step 2: Download binary
            headers = {'Authorization': f'Bearer {account.access_token}'}
            response = requests.get(media_url, headers=headers, timeout=30)
            response.raise_for_status()

            file_data = base64.b64encode(response.content)

            # Determine filename
            filename = media_data.get('filename', f'whatsapp_media_{media_id}')
            ext_map = {
                'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp',
                'video/mp4': '.mp4', 'audio/ogg': '.ogg', 'audio/mpeg': '.mp3',
                'application/pdf': '.pdf',
            }
            if '.' not in filename:
                filename += ext_map.get(mime_type, '')

            attachment = request.env['ir.attachment'].sudo().create({
                'name': filename,
                'type': 'binary',
                'datas': file_data,
                'mimetype': mime_type,
                'res_model': 'wa.message',
            })
            return attachment

        except Exception as e:
            _logger.exception("Error downloading media %s: %s", media_id, e)
            return None
