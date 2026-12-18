import base64
import logging
import uuid
from datetime import timedelta
import requests
import mimetypes
from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class WaAccount(models.Model):
    _name = 'wa.account'
    _description = 'WhatsApp Account'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    name = fields.Char(required=True, tracking=True)
    image_1920 = fields.Image(string="Profile Picture")
    access_token = fields.Char(
        required=True
    )
    app_id = fields.Char(required=True, string="App ID")
    app_secret = fields.Char(
        string="App Secret",
        help="Meta App Secret for webhook signature verification (X-Hub-Signature-256). "
             "Found in Meta App Dashboard > App Settings > Basic.",
    )
    token_type = fields.Selection(
        selection=[
            ('unknown', 'Unknown'),
            ('short_lived', 'Short-Lived'),
            ('long_lived', 'Long-Lived'),
        ],
        default='unknown',
        string="Token Type",
        help="Type of access token. Short-lived tokens expire in ~1-2 hours. "
             "Long-lived tokens last ~60 days.",
    )
    token_expires_at = fields.Datetime(
        string="Token Expires At",
        help="When the current access token expires. "
             "The system will auto-renew before expiry.",
    )
    token_last_refreshed = fields.Datetime(
        string="Token Last Refreshed",
        readonly=True,
    )
    waba_id = fields.Char(required=True, string="WABA ID")
    phone_number_id = fields.Char(required=True, string="Phone Number ID")
    phone_display = fields.Char(string="Display Phone", readonly=True)
    graph_api_version = fields.Char(default='v22.0', string="API Version")
    webhook_verify_token = fields.Char(string="Verify Token")
    webhook_url = fields.Char(
        string="Webhook URL",
    )
    bot_user_id = fields.Many2one(
        'res.users',
        required=True,
        string="Bot User",
        default=lambda self: self.env.user,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('connected', 'Connected'),
            ('error', 'Error'),
        ],
        default='draft',
        tracking=True,
    )
    connection_error = fields.Text(readonly=True)
    quality_rating = fields.Selection(
        selection=[
            ('green', 'Green'),
            ('yellow', 'Yellow'),
            ('red', 'Red'),
            ('unknown', 'Unknown'),
        ],
        default='unknown',
    )
    messaging_tier = fields.Selection(
        selection=[
            ('TIER_1K', 'Tier 1 (1K)'),
            ('TIER_2K', 'Tier 2 (10K)'),
            ('TIER_3K', 'Tier 3 (100K)'),
            ('TIER_4K', 'Tier 4 (Unlimited)'),
            ('unknown', 'Unknown'),
        ],
        default='unknown',
    )
    business_name = fields.Char(readonly=True)
    is_official_business_account = fields.Boolean(
        string="Official Business Account (Green Tick)",
        readonly=True,
    )
    phone_number_status = fields.Char(string="Phone Status", readonly=True)
    name_status = fields.Char(string="Name Status", readonly=True)
    about = fields.Char(string="About", readonly=True, help="Profile short bout text")
    description = fields.Text(string="Description", readonly=True)
    email = fields.Char(string="Email", readonly=True)
    websites = fields.Char(string="Websites", readonly=True)
    waba_name = fields.Char(string="WABA Name", readonly=True)
    waba_currency = fields.Char(string="Currency", readonly=True)
    waba_timezone = fields.Char(string="Timezone", readonly=True)
    waba_namespace = fields.Char(string="Template Namespace", readonly=True)
    member_ids = fields.Many2many(
        'res.users',
        'wa_account_member_rel',
        'account_id',
        'user_id',
        string="Extra Members",
        help="Additional users who will be added as channel members "
             "when a new WhatsApp conversation is created.",
    )

    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
    )

  
    # -------------------------------------------------------------------------
    # ONCHANGE METHODS
    # -------------------------------------------------------------------------
    @api.onchange('access_token')
    def _onchange_access_token(self):
        """When access token changes, clear connection status and errors."""
        for record in self:
            record.state = 'draft'
            record.token_type = 'unknown'
            record.token_expires_at = False
            record.token_last_refreshed = False

    # -------------------------------------------------------------------------
    # BUSINESS METHODS
    # -------------------------------------------------------------------------
    def _get_graph_url(self):
        """Return the base Graph API URL for this account."""
        self.ensure_one()
        return f"https://graph.facebook.com/{self.graph_api_version or 'v22.0'}"

    def _api_call(self, endpoint, method='GET', json_data=None, files=None, timeout=30):
        """Execute an API call against the Meta Graph API.

        :param str endpoint: API endpoint path (e.g. '/me')
        :param str method: HTTP method (GET, POST, DELETE, ...)
        :param dict json_data: JSON payload for POST/PUT requests
        :param dict files: Files to upload
        :param int timeout: Request timeout in seconds
        :return: Parsed JSON response
        :rtype: dict
        :raises UserError: When the API returns an error
        """
        self.ensure_one()
        if endpoint and not endpoint.startswith('/'):
            endpoint = '/' + endpoint
        url = self._get_graph_url() + endpoint
        headers = {
            'Authorization': f'Bearer {self.access_token}',
        }
        try:
            kwargs = {'headers': headers, 'timeout': timeout}
            if files:
                # For multipart upload, don't send json - use files dict
                kwargs['files'] = files
            elif json_data:
                kwargs['json'] = json_data
            response = requests.request(method, url, **kwargs)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError:
            try:
                error_data = response.json()
                error_info = error_data.get('error', {})
                error_message = error_info.get('error_user_msg') or error_info.get('message') or _('Unknown API error')
                error_code = error_info.get('code', '')
                raise UserError(
                    _('WhatsApp API Error %(code)s: %(message)s',
                      code=error_code, message=error_message)
                )
            except (ValueError, KeyError):
                raise UserError(
                    _('WhatsApp API Error: %s', response.text)
                )
        except requests.exceptions.ConnectionError as e:
            _logger.error('WhatsApp API connection error: %s', e)
            raise UserError(
                _('Could not connect to WhatsApp API. Please check your network connection.')
            )
        except requests.exceptions.Timeout as e:
            _logger.error('WhatsApp API timeout: %s', e)
            raise UserError(
                _('WhatsApp API request timed out. Please try again later.')
            )
        except requests.exceptions.RequestException as e:
            _logger.error('WhatsApp API request error: %s', e)
            raise UserError(
                _('WhatsApp API request failed: %s', str(e))
            )

    def action_test_connection(self):
        """Test the connection to the WhatsApp Business API and update account
        details upon success."""
        self.ensure_one()
        try:
            # Step 1: Validate access token
            self._api_call('/me?fields=id,name')

            # Step 2: Validate WABA access and fetch details
            waba_data = self._api_call(
                f'/{self.waba_id}'
                f'?fields=name,currency,timezone_id,message_template_namespace'
            )

            # Step 3: Fetch phone number details
            phone_data = self._api_call(
                f'/{self.phone_number_id}'
                f'?fields=display_phone_number,quality_rating,'
                f'messaging_limit_tier,verified_name,is_official_business_account,'
                f'status,name_status'
            )

            # Map quality rating from Meta format to selection value
            quality_map = {
                'GREEN': 'green',
                'YELLOW': 'yellow',
                'RED': 'red',
            }
            quality_value = quality_map.get(
                (phone_data.get('quality_rating') or '').upper(),
                'unknown',
            )   
            # Map messaging tier
            tier_value = phone_data.get('messaging_limit_tier', 'unknown')
            valid_tiers = ('TIER_1K', 'TIER_2K', 'TIER_3K', 'TIER_4K')
            if tier_value not in valid_tiers:
                tier_value = 'unknown'

            # Step 4: Fetch business profile details to get the profile picture and other info
            # Note: For some API versions, this requires the whatsapp_business_profile endpoint
            image_base64 = False
            about = False
            description = False
            email = False
            websites = False
            try:
                profile_data = self._api_call(
                    f'/{self.phone_number_id}/whatsapp_business_profile'
                    f'?fields=profile_picture_url,about,description,email,websites'
                )
                
                profile_list = profile_data.get('data', [])
                if profile_list:
                    profile = profile_list[0]
                    profile_picture_url = profile.get('profile_picture_url')
                    about = profile.get('about')
                    description = profile.get('description')
                    email = profile.get('email')
                    
                    # websites is usually a list, join it to string if present
                    web_list = profile.get('websites', [])
                    if isinstance(web_list, list):
                        websites = ', '.join(web_list)
                    elif isinstance(web_list, str):
                        websites = web_list
                    
                    if profile_picture_url:
                        img_response = requests.get(profile_picture_url, timeout=15)
                        if img_response.status_code == 200:
                            image_base64 = base64.b64encode(img_response.content).decode('utf-8')
            except Exception as e:
                _logger.warning("Could not fetch profile details: %s", e)

            vals_to_write = {
                'phone_display': phone_data.get('display_phone_number', ''),
                'quality_rating': quality_value,
                'messaging_tier': tier_value,
                'business_name': phone_data.get('verified_name', ''),
                'is_official_business_account': phone_data.get('is_official_business_account', False),
                'phone_number_status': phone_data.get('status', ''),
                'name_status': phone_data.get('name_status', ''),
                'waba_name': waba_data.get('name', ''),
                'waba_currency': waba_data.get('currency', ''),        
                'about': about or '',
                'description': description or '',
                'email': email or '',
                'websites': websites or '',
                'state': 'connected',
                'connection_error': False,
            }
            if image_base64:
                vals_to_write['image_1920'] = image_base64

            self.write(vals_to_write)

            # Auto-detect token type and exchange if short-lived
            try:
                self._detect_token_type()
                if self.token_type == 'short_lived' and self.app_id and self.app_secret:
                    self._exchange_for_long_lived_token()
            except Exception as e:
                _logger.warning(
                    "WA Account %s: token detection/exchange during "
                    "connection test: %s", self.name, e,
                )

            msg = _('WhatsApp Business API connection verified successfully.')
            if self.token_type == 'short_lived':
                msg += _(' Note: Token is short-lived and could not be exchanged. '
                         'Please configure App ID and App Secret.')
            elif self.token_type == 'long_lived' and self.token_expires_at:
                msg += _(' Token expires at: %s', self.token_expires_at)

            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Connection Successful'),
                    'message': msg,
                    'type': 'success',
                    'sticky': False,
                },
            }

        except UserError as e:
            self.write({
                'state': 'error',
                'connection_error': str(e),
            })
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Connection Failed'),
                    'message': str(e),
                    'type': 'danger',
                    'sticky': True,
                },
            }

    def action_import_templates(self):
        """Import message templates from the WhatsApp Business Account."""
        self.ensure_one()
        template_obj = self.env['wa.template']
        result = self._api_call(
            f'/{self.waba_id}/message_templates?limit=250&fields=id,name,category,language,status,components,quality_score,rejected_reason,parameter_format'
        )
        templates_data = result.get('data', [])
        imported_count = 0

        # Map Meta template statuses to local selection values
        state_map = {
            'APPROVED': 'approved',
            'PENDING': 'pending',
            'REJECTED': 'rejected',
            'PAUSED': 'paused',
            'DISABLED': 'disabled',
        }
        positional_templates = [tpl for tpl in templates_data if tpl.get('parameter_format') == 'POSITIONAL']
        # print("\n\n positional_templates>>>>>>>>>>>>",positional_templates)
        for tpl in positional_templates:
            meta_id = tpl.get('id', '')
            # Existing template
            existing = template_obj.search([
                ('meta_id', '=', meta_id),
                ('account_id', '=', self.id),
            ], limit=1)
            if existing:
                _logger.info("Template already exists: %s", meta_id)
                continue
            # --- Parse components ---
            components = tpl.get('components', [])
            header_type = 'none'
            header_text = ''
            header_attachment_id = False
            body_text = ''
            footer_text = ''
            button_data = []
            template_type = 'standard'
            carousel_data = []
            
            # Authentication-specific
            auth_otp_type = False
            auth_add_security_text = False
            auth_code_expiry_minutes = 0
            
            # Limited Time Offer specific
            lto_text = False
            lto_has_expiration = False

            for comp in components:
                comp_type = (comp.get('type') or '').upper()
                
                if comp_type == 'HEADER':
                    fmt = (comp.get('format') or '').lower()
                    header_type = fmt if fmt in ('text', 'image', 'video', 'document', 'location') else 'none'
                    if fmt == 'text':
                        header_text = comp.get('text', '')
                    elif fmt in ('image', 'video', 'document'):
                        # Handle media examples/attachments
                        example = comp.get('example', {})
                        # Some API versions/responses include a link directly in examples
                        media_url = example.get('header_handle') or False
                        if media_url and isinstance(media_url, list):
                            try:
                                r = requests.get(media_url[0], timeout=15)
                                if r.status_code == 200:
                                    header_att_data = base64.b64encode(r.content)
                                    mimetype = r.headers.get('Content-Type')
                                    ext = mimetypes.guess_extension(mimetype or '') or ''
                                    # Handle common Meta MIME cases if guess fails
                                    if not ext and fmt == 'image': ext = '.jpg'
                                    elif not ext and fmt == 'video': ext = '.mp4'
                                    elif not ext and fmt == 'document': ext = '.pdf'
                                    
                                    att_name = f"WA_Header_{tpl.get('name')}_{header_type}{ext}"
                                    att_vals = {
                                        'name': att_name,
                                        'datas': header_att_data,
                                        'mimetype': mimetype,
                                        'res_model': 'wa.template',
                                        'type': 'binary',
                                    }
                                   
                                    attachment = self.env['ir.attachment'].create(att_vals)
                                    header_attachment_id = attachment.id
                            except Exception as e:
                                _logger.warning("Failed to download template header media: %s", e)

                elif comp_type == 'BODY':
                    body_text = comp.get('text', '')
                    # Authentication templates often have body with special flags
                    auth_add_security_text = comp.get('add_security_recommendation', False)

                elif comp_type == 'FOOTER':
                    footer_text = comp.get('text', '')
                    # Auth templates store expiry in footer
                    auth_code_expiry_minutes = comp.get('code_expiration_minutes', 0)

                elif comp_type == 'BUTTONS':
                    button_data = comp.get('buttons', [])
                    # Check for OTP button
                    for b in button_data:
                        if b.get('type') == 'OTP':
                            template_type = 'authentication'
                            auth_otp_type = (b.get('otp_type') or 'copy_code').lower()

                elif comp_type == 'LIMITED_TIME_OFFER':
                    template_type = 'limited_time_offer'
                    lto = comp.get('limited_time_offer', {})
                    lto_text = lto.get('text', '')
                    lto_has_expiration = lto.get('has_expiration', False)

                elif comp_type == 'CAROUSEL':
                    template_type = 'carousel'
                    carousel_data = comp.get('cards', [])
                
            # Determine category performance mapping
            meta_status = (tpl.get('status') or '').upper()
            template_state = state_map.get(meta_status, 'pending')

            # Parse quality
            quality = tpl.get('quality_score', {})
            quality_val = 'unknown'
            if isinstance(quality, dict):
                q_str = (quality.get('score') or '').upper()
                quality_val = {'GREEN': 'high', 'YELLOW': 'medium', 'RED': 'low'}.get(q_str, 'unknown')

            vals = {
                'name': tpl.get('name', ''),
                'category': (tpl.get('category') or '').lower(),
                'language': tpl.get('language', ''),
                'state': template_state,
                'meta_id': meta_id,
                'account_id': self.id,
                'template_type': template_type,
                'header_type': header_type,
                'header_text': header_text,
                'body': body_text,
                'footer': footer_text,
                # Auth fields
                'auth_otp_type': auth_otp_type,
                'auth_add_security_text': auth_add_security_text,
                'auth_code_expiry_minutes': auth_code_expiry_minutes,
                # LTO fields
                'lto_text': lto_text,
                'lto_has_expiration': lto_has_expiration,
                'quality_score': quality_val,
                'reject_reason': tpl.get('rejected_reason', ''),
                'company_id': self.company_id.id,
                'header_attachment_ids': [(6, 0, [header_attachment_id])] if header_attachment_id else False,
            }

            
            new_template = template_obj.create(vals)
            write_vals = {
                'button_ids': self._parse_template_buttons(button_data),
                'is_imported': True,
                'variable_ids': self._parse_template_variables(components),
            }
            if template_type == 'carousel' and carousel_data:
                write_vals['carousel_card_ids'] = self._parse_carousel_cards(carousel_data)
            new_template.write(write_vals)
            imported_count += 1

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Templates Imported'),
                'message': _('%s template(s) imported/updated successfully.', imported_count),
                'type': 'success',
                'sticky': False,
            },
        }

    def _parse_template_variables(self, components):
        """Parse variable placeholders from Meta template components.
        
        :param list components: Component list from Meta API
        :return: List of ORM commands for variable_ids
        """
        import re
        commands = []
        for comp in components:
            comp_type = comp.get('type', '').lower()
            text = comp.get('text', '')
            if not text:
                continue
                
            placeholders = re.findall(r'\{\{(\d+)\}\}', text)
            if placeholders:
                example_vals = []
                if comp_type == 'body':
                    examples = comp.get('example', {}).get('body_text', [[]])
                    if examples:
                        example_vals = examples[0]
                else:
                    continue

                # Map placeholders to their integer values and sort
                pi = sorted(list(set([int(p) for p in placeholders])))
                for idx, p in enumerate(pi):
                    sample = ''
                    if idx < len(example_vals):
                        sample = example_vals[idx]
                    commands.append((0, 0, {
                        'component': comp_type,
                        'position': p,
                        'sample_value': sample,
                    }))
        return commands

    def _parse_template_buttons(self, buttons):
        """Parse button data from Meta API into template button command list.
        :param list buttons: List of button dicts from Meta API
        :return: List of ORM commands for One2many field
        """
        commands = []
        for idx, btn in enumerate(buttons):
            b_type = (btn.get('type') or '').lower()
            vals = {
                'sequence': idx,
                'type': b_type,
                'text': btn.get('text', ''),
            }
            if b_type == 'url':
                vals['url'] = btn.get('url', '')
            elif b_type == 'phone_number':
                vals['phone_number'] = btn.get('phone_number', '')
            elif b_type == 'copy_code':
                example = btn.get('example')
                vals['copy_code_example'] = example[0] if isinstance(example, list) and example else ''                
            elif b_type == 'otp':
                vals['otp_type'] = (btn.get('otp_type') or 'copy_code').lower()
            commands.append((0, 0, vals))
        return commands

    def _parse_carousel_cards(self, cards, template=None):
        """Parse carousel card components including media headers and buttons.
        :param list cards: List of card dicts from Meta API
        :param recordset template: Existing wa.template record for attachment reuse
        :return: List of ORM commands for carousel_card_ids One2many
        """
        commands = []
        for idx, card in enumerate(cards):
            card_components = card.get('components', [])
            body_text = ''
            header_attachment_id = False
            card_button_data = []
            
            existing_card = False
            if template and template.carousel_card_ids and idx < len(template.carousel_card_ids):
                existing_card = template.carousel_card_ids[idx]

            for comp in card_components:
                c_type = (comp.get('type') or '').upper()
                if c_type == 'HEADER':
                    fmt = (comp.get('format') or '').lower()
                    if fmt in ('image', 'video'):
                        example = comp.get('example', {})
                        media_url = example.get('header_handle', [False])[0]
                        if media_url:
                            try:
                                r = requests.get(media_url, timeout=15)
                                if r.status_code == 200:
                                    att_data = base64.b64encode(r.content)
                                    mimetype = r.headers.get('Content-Type')
                                    ext = mimetypes.guess_extension(mimetype or '') or ('.jpg' if fmt == 'image' else '.mp4')
                                    att_name = f"WA_Card_{idx}_{fmt}{ext}"
                                    
                                    att_vals = {
                                        'name': att_name,
                                        'datas': att_data,
                                        'mimetype': mimetype,
                                        'res_model': 'wa.template.carousel.card',
                                        'type': 'binary',
                                    }
                                    if existing_card and existing_card.header_attachment_ids:
                                        attachment = existing_card.header_attachment_ids[0]
                                        attachment.write(att_vals)
                                    else:
                                        attachment = self.env['ir.attachment'].create(att_vals)
                                    header_attachment_id = attachment.id
                            except Exception as e: 
                                _logger.info(f"Error in header attachment: {e}")
                                pass
                elif c_type == 'BODY':
                    body_text = comp.get('text', '')
                elif c_type == 'BUTTONS':
                    card_button_data = comp.get('buttons', [])
            
            card_vals = {
                'sequence': idx,
                'body': body_text,
                'header_attachment_ids': [(6, 0, [header_attachment_id])] if header_attachment_id else False,
                'button_ids': self._parse_template_buttons(card_button_data),
                'variable_ids': self._parse_template_variables(card_components),
            }
            commands.append((0, 0, card_vals))
        return commands

    def _upload_media_for_sending(self, attachment):
        """Upload an ir.attachment to Meta via the Media API for message sending.

        Uses POST /{phone_number_id}/media (multipart form-data).
        Returns a media ID that can be used in message payloads as {'id': media_id}.

        :param recordset attachment: ir.attachment record with binary data
        :return: Media ID string
        :rtype: str
        :raises UserError: If the upload fails
        """
        self.ensure_one()
        import io
        file_data = base64.b64decode(attachment.datas)
        file_type = attachment.mimetype or 'application/octet-stream'
        file_name = attachment.name or 'document'

        result = self._api_call(
            f'/{self.phone_number_id}/media',
            method='POST',
            files={
                'file': (file_name, io.BytesIO(file_data), file_type),
                'messaging_product': (None, 'whatsapp'),
                'type': (None, file_type),
            },
            timeout=60,
        )
        media_id = result.get('id')
        if not media_id:
            raise UserError(_('Failed to upload media to WhatsApp. No media ID returned.'))
        return media_id

    def _upload_media_for_template(self, attachment):
        """Upload an ir.attachment to Meta via the Resumable Upload API.

        This is required for template approval — Meta expects a media handle
        (not a URL) in the header_handle field.

        Step 1: POST /{app_id}/uploads  →  returns upload session ID
        Step 2: POST /{upload_session_id}  →  returns media handle {h: "..."}

        :param recordset attachment: ir.attachment record with binary data
        :return: Media handle string for use in header_handle
        :rtype: str
        :raises UserError: If the upload fails
        """
        self.ensure_one()
        file_data = base64.b64decode(attachment.datas)
        file_length = len(file_data)
        file_type = attachment.mimetype or 'application/octet-stream'

        # Step 1: Create upload session
        session_result = self._api_call(
            f'/{self.app_id}/uploads',
            method='POST',
            json_data={
                'file_length': file_length,
                'file_type': file_type,
            },
        )
        upload_session_id = session_result.get('id')
        if not upload_session_id:
            raise UserError(_('Failed to create upload session for media.'))

        # Step 2: Upload file bytes
        url = f"{self._get_graph_url()}/{upload_session_id}"
        headers = {
            'Authorization': f'OAuth {self.access_token}',
            'file_offset': '0',
            'Content-Type': file_type,
        }
        try:
            response = requests.post(url, headers=headers, data=file_data, timeout=60)
            response.raise_for_status()
            result = response.json()
        except requests.exceptions.RequestException as e:
            _logger.error('Media upload failed: %s', e)
            raise UserError(_('Failed to upload media to Meta: %s', str(e)))

        handle = result.get('h')
        if not handle:
            raise UserError(_('Meta did not return a media handle after upload.'))

        return handle

    # -------------------------------------------------------------------------
    # TOKEN MANAGEMENT
    # -------------------------------------------------------------------------
    def _detect_token_type(self):
        """Detect whether the current token is short-lived or long-lived by
        calling the token debug endpoint.

        Updates token_type and token_expires_at based on the API response.
        """
        self.ensure_one()
        if not self.access_token or not self.app_id:
            return
        try:
            url = (
                f"https://graph.facebook.com/debug_token"
                f"?input_token={self.access_token}"
                f"&access_token={self.access_token}"
            )
            response = requests.get(url, timeout=15)
            response.raise_for_status()
            data = response.json().get('data', {})

            expires_at = data.get('expires_at', 0)
            is_valid = data.get('is_valid', False)

            if not is_valid:
                _logger.warning(
                    "WA Account %s: token is no longer valid.", self.name,
                )
                self.write({
                    'token_type': 'unknown',
                    'token_expires_at': False,
                })
                return

            if expires_at == 0:
                # Never-expiring (system user token) — treat as long-lived
                self.write({
                    'token_type': 'long_lived',
                    'token_expires_at': False,
                })
            else:
                from datetime import datetime
                expire_dt = fields.Datetime.to_string(
                    datetime.utcfromtimestamp(expires_at)
                )
                now = fields.Datetime.now()
                expire_aware = fields.Datetime.from_string(expire_dt)
                # Short-lived tokens expire within ~2 hours
                is_short = (expire_aware - now) < timedelta(hours=3)
                self.write({
                    'token_type': 'short_lived' if is_short else 'long_lived',
                    'token_expires_at': expire_dt,
                })
        except Exception as e:
            _logger.warning(
                "WA Account %s: could not detect token type: %s",
                self.name, e,
            )

    def _exchange_for_long_lived_token(self):
        """Exchange a short-lived token for a long-lived one using the
        Meta OAuth endpoint.

        Requires app_id and app_secret to be configured.

        :return: True if exchange succeeded, False otherwise
        :rtype: bool
        """
        self.ensure_one()
        if not self.app_id or not self.app_secret:
            _logger.warning(
                "WA Account %s: cannot exchange token — "
                "app_id and app_secret are required.", self.name,
            )
            return False

        try:
            url = (
                f"https://graph.facebook.com/{self.graph_api_version or 'v22.0'}"
                f"/oauth/access_token"
                f"?grant_type=fb_exchange_token"
                f"&client_id={self.app_id}"
                f"&client_secret={self.app_secret}"
                f"&fb_exchange_token={self.access_token}"
            )
            response = requests.get(url, timeout=15)
            response.raise_for_status()
            data = response.json()

            new_token = data.get('access_token')
            expires_in = data.get('expires_in')  # seconds

            if not new_token:
                _logger.error(
                    "WA Account %s: token exchange returned no access_token.",
                    self.name,
                )
                return False

            vals = {
                'access_token': new_token,
                'token_type': 'long_lived',
                'token_last_refreshed': fields.Datetime.now(),
            }
            if expires_in:
                vals['token_expires_at'] = (
                    fields.Datetime.now() + timedelta(seconds=int(expires_in))
                )
            else:
                vals['token_expires_at'] = (
                    fields.Datetime.now() + timedelta(days=60)
                )

            self.write(vals)
            _logger.info(
                "WA Account %s: successfully exchanged for long-lived token "
                "(expires in %s seconds).", self.name, expires_in,
            )
            return True

        except requests.exceptions.HTTPError as e:
            try:
                error_data = e.response.json()
                error_msg = error_data.get('error', {}).get('message', str(e))
            except Exception:
                error_msg = str(e)
            _logger.error(
                "WA Account %s: token exchange failed: %s",
                self.name, error_msg,
            )
            return False
        except Exception as e:
            _logger.error(
                "WA Account %s: token exchange error: %s", self.name, e,
            )
            return False

    def _refresh_long_lived_token(self):
        """Refresh a long-lived token before it expires.

        Long-lived tokens can be refreshed to get a new long-lived token
        as long as the current token is still valid.

        :return: True if refresh succeeded, False otherwise
        :rtype: bool
        """
        self.ensure_one()
        if not self.app_id or not self.app_secret:
            _logger.warning(
                "WA Account %s: cannot refresh token — "
                "app_id and app_secret are required.", self.name,
            )
            return False

        # Use the same exchange endpoint — Meta allows refreshing
        # long-lived tokens the same way
        return self._exchange_for_long_lived_token()

    @api.model
    def _cron_refresh_tokens(self):
        """Cron job: auto-refresh tokens that are close to expiry.

        Logic:
        1. Find all connected accounts with app_id + app_secret configured.
        2. For accounts with unknown token type → detect it first.
        3. Short-lived tokens → exchange immediately (they expire in ~1-2 hours).
        4. Long-lived tokens → only refresh if expiring within 7 days.
        5. Tokens with no expiry or expiry > 7 days → skip (still valid).
        """
        now = fields.Datetime.now()
        refresh_threshold = now + timedelta(days=7)

        accounts = self.search([
            ('state', '=', 'connected'),
            ('app_id', '!=', False),
            ('app_secret', '!=', False),
        ])

        for account in accounts:
            try:
                # Step 1: detect token type if unknown
                if account.token_type == 'unknown':
                    account._detect_token_type()

                # Step 2: handle short-lived → exchange immediately
                if account.token_type == 'short_lived':
                    _logger.info(
                        "WA Account %s: short-lived token detected, "
                        "exchanging for long-lived.", account.name,
                    )
                    account._exchange_for_long_lived_token()
                    continue

                # Step 3: handle long-lived → only refresh if close to expiry
                if account.token_type == 'long_lived':
                    if not account.token_expires_at:
                        # No expiry set (e.g. system user token) → skip
                        _logger.debug(
                            "WA Account %s: long-lived token with no expiry, "
                            "skipping refresh.", account.name,
                        )
                        continue
                    if account.token_expires_at > refresh_threshold:
                        # Still valid for more than 7 days → skip
                        _logger.debug(
                            "WA Account %s: token expires at %s, still valid, "
                            "skipping refresh.", account.name,
                            account.token_expires_at,
                        )
                        continue
                    # Expiring within 7 days → refresh
                    _logger.info(
                        "WA Account %s: token expires at %s (within 7 days), "
                        "refreshing.", account.name, account.token_expires_at,
                    )
                    account._refresh_long_lived_token()

            except Exception as e:
                _logger.error(
                    "WA Account %s: cron token refresh failed: %s",
                    account.name, e,
                )

    def action_regenerate_verify_token(self):
        """Generate a new random webhook verify token."""
        self.ensure_one()
        self.webhook_url = (
            f"{self.get_base_url()}/whatsapp/webhook"
        )
        self.webhook_verify_token = uuid.uuid4().hex[:16]


