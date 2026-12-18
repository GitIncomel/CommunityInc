from odoo import api, fields, models, _
from odoo.exceptions import UserError
import hashlib
import re
import logging

_logger = logging.getLogger(__name__)


class WaTemplate(models.Model):
    _name = 'wa.template'
    _description = 'WhatsApp Template'
    _rec_name = 'name'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    # -------------------------------------------------------------------------
    # LANGUAGE SELECTION
    # -------------------------------------------------------------------------
    @api.model
    def _get_language_selection(self):
        """Return the list of Meta-supported WhatsApp template languages."""
        return [
            ('af', 'Afrikaans'),
            ('sq', 'Albanian'),
            ('am', 'Amharic'),
            ('ar', 'Arabic'),
            ('az', 'Azerbaijani'),
            ('bn', 'Bengali'),
            ('bg', 'Bulgarian'),
            ('my', 'Burmese'),
            ('ca', 'Catalan'),
            ('zh_CN', 'Chinese (Simplified)'),
            ('zh_TW', 'Chinese (Traditional)'),
            ('hr', 'Croatian'),
            ('cs', 'Czech'),
            ('da', 'Danish'),
            ('nl', 'Dutch'),
            ('en', 'English'),
            ('en_GB', 'English (UK)'),
            ('en_US', 'English (US)'),
            ('et', 'Estonian'),
            ('fil', 'Filipino'),
            ('fi', 'Finnish'),
            ('fr', 'French'),
            ('ka', 'Georgian'),
            ('de', 'German'),
            ('el', 'Greek'),
            ('gu', 'Gujarati'),
            ('ha', 'Hausa'),
            ('he', 'Hebrew'),
            ('hi', 'Hindi'),
            ('hu', 'Hungarian'),
            ('id', 'Indonesian'),
            ('ga', 'Irish'),
            ('is', 'Icelandic'),
            ('it', 'Italian'),
            ('ja', 'Japanese'),
            ('kn', 'Kannada'),
            ('kk', 'Kazakh'),
            ('rw', 'Kinyarwanda'),
            ('ko', 'Korean'),
            ('ky', 'Kyrgyz'),
            ('lo', 'Lao'),
            ('lv', 'Latvian'),
            ('lt', 'Lithuanian'),
            ('lb', 'Luxembourgish'),
            ('mk', 'Macedonian'),
            ('mg', 'Malagasy'),
            ('ms', 'Malay'),
            ('ml', 'Malayalam'),
            ('mr', 'Marathi'),
            ('nb', 'Norwegian (Bokmal)'),
            ('no', 'Norwegian'),
            ('fa', 'Persian'),
            ('pl', 'Polish'),
            ('pt_BR', 'Portuguese (Brazil)'),
            ('pt_PT', 'Portuguese (Portugal)'),
            ('pa', 'Punjabi'),
            ('ro', 'Romanian'),
            ('ru', 'Russian'),
            ('sr', 'Serbian'),
            ('sk', 'Slovak'),
            ('sl', 'Slovenian'),
            ('so', 'Somali'),
            ('es', 'Spanish'),
            ('es_AR', 'Spanish (Argentina)'),
            ('es_MX', 'Spanish (Mexico)'),
            ('sw', 'Swahili'),
            ('sv', 'Swedish'),
            ('ta', 'Tamil'),
            ('te', 'Telugu'),
            ('th', 'Thai'),
            ('tr', 'Turkish'),
            ('uk', 'Ukrainian'),
            ('ur', 'Urdu'),
            ('uz', 'Uzbek'),
            ('vi', 'Vietnamese'),
            ('zu', 'Zulu'),
        ]

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    name = fields.Char(required=True, tracking=True)
    account_id = fields.Many2one(
        'wa.account',
        ondelete='cascade',
        domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)],
    )
    category = fields.Selection(
        selection=[
            ('marketing', 'Marketing'),
            ('utility', 'Utility'),
            ('authentication', 'Authentication'),
        ],
        required=True,
        default='marketing',
    )
    language = fields.Selection(
        default='en',
        selection='_get_language_selection',
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('pending', 'Pending'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
            ('paused', 'Paused'),
            ('disabled', 'Disabled'),
            ('flagged', 'Flagged'),
            ('archived', 'Archived'),
        ],
        default='draft',
        tracking=True,
    )
    reject_reason = fields.Text()
    meta_id = fields.Char(string="Meta Template ID", index=True,copy=False)
    template_type = fields.Selection(
        selection=[
            ('standard', 'Standard'),
            ('carousel', 'Carousel'),
            ('limited_time_offer', 'Limited Time Offer'),
            ('authentication', 'Authentication'),
        ],
        default='standard',
    )
    is_imported = fields.Boolean(string="Imported")
    # -- Header --
    header_type = fields.Selection(
        selection=[
            ('none', 'None'),
            ('text', 'Text'),
            ('image', 'Image'),
            ('video', 'Video'),
            ('document', 'Document'),
            ('location', 'Location'),
        ],
        default='none',
    )
    header_text = fields.Char()
    header_attachment_ids = fields.Many2many('ir.attachment', string="Header Attachments")
    # -- Body / Footer --
    body = fields.Text(required=True)
    footer = fields.Char(size=60)

    # -- Sub-records --
    variable_ids = fields.One2many(
        'wa.template.variable',
        'template_id',
    )
    button_ids = fields.One2many(
        'wa.template.button',
        'template_id',
    )
    carousel_card_ids = fields.One2many(
        'wa.template.carousel.card',
        'template_id',
    )

    # -- Authentication-specific --
    auth_add_security_text = fields.Boolean()
    auth_code_expiry_minutes = fields.Integer(default=10)
    auth_otp_type = fields.Selection(
        selection=[
            ('copy_code', 'Copy Code'),
            ('one_tap', 'One Tap'),
            ('zero_tap', 'Zero Tap'),
        ],
    )

    # -- Limited Time Offer --
    lto_text = fields.Char(string="Offer Text", size=16)
    lto_has_expiration = fields.Boolean(string="Has Expiration")
    lto_expiration_time = fields.Datetime(
        string="Offer Expiration Time",
        help="When set, the expiration countdown is included in the LTO message. "
             "This value is stored on the template and used for every send.",
    )

    # -- Location header --
    location_name = fields.Char()
    location_address = fields.Char()
    location_latitude = fields.Float()
    location_longitude = fields.Float()

    # -- Dynamic model binding --
    model_id = fields.Many2one('ir.model', string="Target Model")

    # -- Quality & stats --
    quality_score = fields.Selection(
        selection=[
            ('unknown', 'Unknown'), 
            ('high', 'High'),
            ('medium', 'Medium'),
            ('low', 'Low'),
        ],
        default='unknown',
    )
    total_sent = fields.Integer(compute='_compute_stats')
    total_delivered = fields.Integer(compute='_compute_stats')
    total_read = fields.Integer(compute='_compute_stats')

    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
    )

    # -------------------------------------------------------------------------
    # ONCHANGE
    # -------------------------------------------------------------------------
    @api.onchange('name')
    def _onchange_name(self):
        """Auto-sanitize template name: lowercase, underscores, no specials."""
        if self.name:
            sanitized = self.name.strip().lower()
            sanitized = re.sub(r'\s+', '_', sanitized)
            sanitized = re.sub(r'[^a-z0-9_]', '', sanitized)
            self.name = sanitized

    # -------------------------------------------------------------------------
    # CONSTRAIN
    # -------------------------------------------------------------------------
    @api.constrains('header_attachment_ids')
    def _check_header_attachment_size(self):
        for record in self:
            if record.header_type in ['image', 'video', 'document']:
                if len(record.header_attachment_ids) > 1:
                    raise UserError(_("Header attachment length should not be more than 1 for header type: %s", record.header_type))

    def _check_lto_requirements(self):
        """Validate Limited Time Offer requirements per Meta API rules.
        LTO requires:
        1. Footer text
        2. LTO offer text
        3. A COPY_CODE button at index 0
        4. A URL button at index 1
        """

        if not self.lto_text:
            raise UserError(_("Limited Time Offer templates require an 'Offer Text'."))
        
        btns = self.button_ids.sorted('sequence')
        if not btns:
            raise UserError(_("Limited Time Offer templates require both a 'Copy Code' and a 'URL' button."))
        
        if btns[0].type != 'copy_code':
            raise UserError(_("The first button must be of type 'Copy Code' for Limited Time Offer templates."))
        
        if len(btns) < 2:
            raise UserError(_("Limited Time Offer templates require a 'URL' button at index 1 when a 'Copy Code' button is present."))
        
        if btns[1].type != 'url':
            raise UserError(_("The second button (index 1) must be of type 'URL' for Limited Time Offer templates."))
        
        if self.lto_has_expiration and not self.lto_expiration_time:
            raise UserError(_("Limited Time Offer templates with expiration enabled require an 'Offer Expiration Time'."))

    def _check_media_size_requirements(self):
        """Check media size and type requirements per WhatsApp/Meta rules.
        Referred Doc: https://docs.messangi.com/docs/creating-sending-whatsapp-media-message-template
        Limits:
        - Image: .jpg, .png, Max 5MB
        - Video: .mp4, .3gpp, Max 5MB
        - Document: .pdf, Max 5MB
        """
        self.ensure_one()
        MAX_SIZE = 5 * 1024 * 1024  # 5 MB
        
        # 1. Header Media
        if self.header_type in ('image', 'video', 'document'):
            if self.header_attachment_ids:
                attachment = self.header_attachment_ids[0]
                if attachment.file_size > MAX_SIZE:
                    raise UserError(_(
                        "The header %s is too large (%0.2f MB). Maximum size allowed is 5 MB.",
                        self.header_type, attachment.file_size / (1024 * 1024)
                    ))
                
                # Format checks
                mimetype = attachment.mimetype or ''
                if self.header_type == 'image' and not (mimetype in ('image/jpeg', 'image/png')):
                    raise UserError(_("Header image must be in JPG or PNG format."))
                if self.header_type == 'video' and not (mimetype in ('video/mp4', 'video/3gpp')):
                    raise UserError(_("Header video must be in MP4 or 3GPP format."))
                if self.header_type == 'document' and not (mimetype == 'application/pdf'):
                    raise UserError(_("Header document must be in PDF format."))

        # 2. Carousel Cards
        if self.template_type == 'carousel':
            for i, card in enumerate(self.carousel_card_ids, 1):
                if card.header_attachment_ids:
                    attachment = card.header_attachment_ids[0]
                    if attachment.file_size > MAX_SIZE:
                        mimetype = attachment.mimetype or ''
                        media_type = 'video' if 'video' in mimetype else 'image'
                        raise UserError(_(
                            "The media in carousel card %d is too large (%0.2f MB). Maximum size allowed is 5 MB.",
                            i, attachment.file_size / (1024 * 1024)
                        ))
                    
                    # Carousel format checks
                    mimetype = attachment.mimetype or ''
                    if 'image' in mimetype and not (mimetype in ('image/jpeg', 'image/png')):
                        raise UserError(_("Carousel card %d image must be in JPG or PNG format.", i))
                    if 'video' in mimetype and not (mimetype in ('video/mp4', 'video/3gpp')):
                        raise UserError(_("Carousel card %d video must be in MP4 or 3GPP format.", i))

       
    # -------------------------------------------------------------------------
    # COMPUTE METHODS
    # -------------------------------------------------------------------------
    def _compute_stats(self):
        """Compute message statistics grouped by status."""
        message_obj = self.env['wa.message']
        for record in self:
            if not record.id:
                record.total_sent = 0
                record.total_delivered = 0
                record.total_read = 0
                continue

            domain = [('template_id', '=', record.id)]
            results = message_obj._read_group(
                domain,
                groupby=['status'],
                aggregates=['__count'],
            )
            counts = {status: status_count for status, status_count in results}
            read = counts.get('read', 0)
            delivered = counts.get('delivered', 0) + read
            sent = counts.get('sent', 0) + delivered
            record.total_read = read
            record.total_delivered = delivered
            record.total_sent = sent

    # -------------------------------------------------------------------------
    # SENDING METHODS
    # -------------------------------------------------------------------------
    def send_to_phone(self, phone, variable_values=None, header_attachment=None,
                      button_params=None, res_model=None, res_id=None):
        """Centralized method to send this template message to a phone number.

        Auto-resolves header attachment from template when not provided.
        Auto-builds button parameters from template buttons when not provided.
        LTO expiration time is read directly from the template (self.lto_expiration_time).

        :param str phone: Recipient phone number in international format
        :param dict variable_values: Mapping of component variables
            e.g. {'body': {1: 'John', 2: 'Order-123'}}
        :param recordset header_attachment: ir.attachment record for media header
            (auto-resolved from template header_attachment_ids if not provided)
        :param list button_params: List of button parameter dicts
            (auto-built from template button_ids if not provided)
        :param str res_model: Model name for attaching the message
        :param str/int res_id: Record ID for attaching the message
        :return: Created wa.message record
        :rtype: recordset
        """
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(
                _('Template "%s" must be approved before sending.', self.name)
            )

        # Auto-resolve header attachment from template
        if header_attachment is None and self.header_type in ('image', 'video', 'document'):
            if self.header_attachment_ids:
                header_attachment = self.header_attachment_ids[0]

        # Auto-build button params from template buttons
        if button_params is None:
            button_params = self._build_button_params()

        payload = self._build_meta_payload(
            phone,
            variable_values=variable_values,
            header_attachment=header_attachment,
            button_params=button_params,
        )
        result = self.account_id._api_call(
            f'/{self.account_id.phone_number_id}/messages',
            method='POST',
            json_data=payload,
        )
        messages = result.get('messages', [])
        wa_message_id = messages[0].get('id', '') if messages else ''

        log_body = self.body or ''
        if variable_values:
            def replacer(match):
                pos = int(match.group(1))
                return self._resolve_variable_value('body', pos, variable_values)
            log_body = re.sub(r'\{\{(\d+)\}\}', replacer, log_body)

        vals = {
            'wamid': wa_message_id,
            'account_id': self.account_id.id,
            'template_id': self.id,
            'phone': phone,
            'message_type': 'template',
            'status': 'sent',
            'sent_at': fields.Datetime.now(),
            'direction': 'outbound',
            'body': re.sub('<[^<]+?>', '', log_body).strip(),
            'attachment_ids': [(6, 0, header_attachment.ids)] if header_attachment else False,
            'company_id': self.company_id.id,
        }
        if res_model:
            model = self.env['ir.model'].sudo().search([('model', '=', res_model)], limit=1)
            if model:
                vals['res_model_id'] = model.id
        if res_id:
            vals['res_id'] = str(res_id)

        message = self.env['wa.message'].create(vals)

        return message

    def send_to_record(self, record):
        """Send this template message by resolving variables from a record.

        :param recordset record: Single record to resolve variables from
        :return: Created wa.message record
        :rtype: recordset
        """
        self.ensure_one()
        record.ensure_one()

        # Resolve phone number from record
        phone = False
        if hasattr(record, 'phone') and record.phone:
            phone = record.phone
        elif hasattr(record, 'partner_id') and record.partner_id:
            phone = record.partner_id.phone

        if not phone:
            raise UserError(
                _('Could not determine phone number from the record.')
            )

        # Resolve variable values from field mappings
        variable_values = {}
        for var in self.variable_ids:
            component = var.component
            if component not in variable_values:
                variable_values[component] = {}

            value = ''
            if var.field_id:
                try:
                    field_value = record[var.field_id.name]
                    if field_value is not False and field_value is not None:
                        value = str(field_value)
                except (KeyError, AttributeError):
                    _logger.warning(
                        'Field %s not found on record %s',
                        var.field_id.name, record,
                    )
            variable_values[component][var.position] = value or var.sample_value or ''
        return self.send_to_phone(
            phone,
            variable_values=variable_values,
            res_model=record._name,
            res_id=record.id,
        )

    def resolve_variables(self, res_model, res_id):
        """Evaluate and return variables for a record based on their field mappings.
        Returns a dict of resolved values.
        """
        self.ensure_one()
        try:
            source_record = self.env[res_model].browse(int(res_id))
            if not source_record.exists():
                return {}
        except Exception:
            return {}

        target_record = source_record
        if res_model != self.model_id.model:
            if res_model == 'discuss.channel' and self.model_id.model == 'res.partner':
                target_record = getattr(source_record, 'wa_partner_id', None)
            else:
                target_record = None

        vals = {}
        for var in self.variable_ids:
            key = f"{var.component}_{var.position}"
            if var.field_id and target_record:
                try:
                    field_value = target_record[var.field_id.name]
                    if field_value is not False and field_value is not None:
                        if isinstance(field_value, models.BaseModel):
                            vals[key] = field_value.display_name or ''
                        else:
                            vals[key] = str(field_value)
                except Exception:
                    pass

        if self.template_type == 'carousel':
            for card_idx, card in enumerate(self.carousel_card_ids.sorted('sequence')):
                for var in card.variable_ids:
                    key = f"card_{card_idx}_{var.component}_{var.position}"
                    if var.field_id and target_record:
                        try:
                            field_value = target_record[var.field_id.name]
                            if field_value is not False and field_value is not None:
                                if isinstance(field_value, models.BaseModel):
                                    vals[key] = field_value.display_name or ''
                                else:
                                    vals[key] = str(field_value)
                        except Exception:
                            pass
        return vals

    # -------------------------------------------------------------------------
    # PAYLOAD BUILDING — HELPERS
    # -------------------------------------------------------------------------
    def _get_attachment_public_url(self, attachment):
        """Generate a publicly accessible URL for an ir.attachment record.

        Used when SENDING template messages — Meta needs a direct media link.

        :param recordset attachment: ir.attachment record
        :return: Public URL string
        :rtype: str
        """
        if attachment.url:
            return attachment.url
        token = hashlib.sha256(
            f'{attachment.id}-{attachment.checksum}-whatsapp'.encode()
        ).hexdigest()[:32]
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')
        return f"{base_url}/whatsapp/media/{attachment.id}/{token}"

    def _upload_attachment_to_meta(self, attachment):
        """Upload an attachment to Meta and return the media handle.

        Used when SUBMITTING templates for approval — Meta requires a media
        handle (from their Resumable Upload API), not a URL.

        :param recordset attachment: ir.attachment record
        :return: Meta media handle string
        :rtype: str
        """
        self.ensure_one()
        return self.account_id._upload_media_for_template(attachment)

    def _resolve_variable_value(self, component, position, variable_values):
        """Resolve a single variable value with fallback strategies.

        Meta template placeholders are 1-based ({{1}}, {{2}}...).
        However, wizard variable records may store positions starting from 0.
        This method handles both cases gracefully.

        :param str component: Component type (typically 'body')
        :param int position: Variable position from regex match (1-based)
        :param dict variable_values: Provided variable values dict
        :return: Resolved value string
        :rtype: str
        """
        
        comp_vals = variable_values.get(component, {})

        # 1. Try exact match (works when records are 1-indexed)
        val = comp_vals.get(position)
        if val is None:
            val = comp_vals.get(str(position))
            
        if val is not None:
            return str(val)

        # 3. Position-based ordering fallback: map n-th placeholder to n-th record
        comp_vars = self.variable_ids.filtered(
            lambda v: v.component == component
        ).sorted('position')
        if comp_vars and 0 < position <= len(comp_vars):
            var_rec = comp_vars[position - 1]
            # Try looking up by the record's actual stored position key
            val = comp_vals.get(var_rec.position)
            if val is None:
                val = comp_vals.get(str(var_rec.position))
                
            if val is not None:
                return str(val)
            # Final fallback: use sample value from the record
            if var_rec.sample_value:
                return str(var_rec.sample_value)

        # 4. Last resort fallback
        return f'val_{position}'

    def _build_button_params(self):
        """Auto-build button parameters from template button_ids.

        Static buttons (phone_number, static url) need no parameters.
        quick_reply, copy_code, flow may have static payload, coupon_code or flow_token.

        :return: List of button parameter dicts
        :rtype: list
        """
        self.ensure_one()
        params = []
        for idx, btn in enumerate(self.button_ids.sorted('sequence')):
            if btn.type == 'quick_reply':
                params.append({
                    'sub_type': 'quick_reply',
                    'index': idx,
                    'parameters': [{
                        'type': 'payload',
                        'payload': btn.text or '',
                    }],
                })
            elif btn.type == 'url':
                # No dynamic url suffix support anymore based on recent changes
                pass
            elif btn.type == 'copy_code':
                params.append({
                    'sub_type': 'copy_code',
                    'index': idx,
                    'parameters': [{
                        'type': 'coupon_code',
                        'coupon_code': btn.copy_code_example or '',
                    }],
                })
            elif btn.type == 'flow':
                params.append({
                    'sub_type': 'flow',
                    'index': idx,
                    'parameters': [{
                        'type': 'action',
                        'action': {
                            'flow_token': f"flow_{self.id}_{btn.id}_{int(fields.Datetime.now().timestamp())}",
                        }
                    }],
                })
        return params

    # -------------------------------------------------------------------------
    # PAYLOAD BUILDING
    # -------------------------------------------------------------------------
    def _build_meta_payload(self, phone, variable_values=None,header_attachment=None,button_params=None,header_media_id=None):
        """Build the complete JSON payload for Meta API POST /{phone_number_id}/messages.

        Handles all template types: standard, carousel, authentication, limited_time_offer.
        Handles all header types: none, text, image, video, document, location.
        LTO expiration is taken directly from self.lto_expiration_time (stored on template).

        :param str phone: Recipient phone number
        :param dict variable_values: Variable values by component
        :param recordset header_attachment: ir.attachment for media header
        :param list button_params: Button parameter dicts
        :return: Complete API payload dict
        :rtype: dict
        """
        self.ensure_one()
        variable_values = variable_values or {}
        if button_params is None:
            button_params = self._build_button_params()
        else:
            button_params = button_params or []

        if self.template_type == 'carousel':
            components = self._build_carousel_send_components(variable_values)
        else:
            components = self._build_standard_send_components(
                variable_values, header_attachment, button_params,
                header_media_id=header_media_id,
            )

        return {
            'messaging_product': 'whatsapp',
            'to': phone,
            'type': 'template',
            'template': {
                'name': self.name,
                'language': {
                    'code': self.language or 'en',
                },
                'components': components,
            },
        }

    def _build_standard_send_components(self, variable_values, header_attachment,
                                     button_params, header_media_id=None):
        """Build components array for standard/auth/LTO template sending.

        For LTO templates, the expiration time is read from self.lto_expiration_time
        (stored directly on the template record).

        :return: List of component dicts for the Meta API
        :rtype: list
        """
        components = []

        # -- Header component --
        if self.header_type in ('image', 'video', 'document'):
            # Use provided attachment or default to the first one stored on the template
            attachment = header_attachment or (self.header_attachment_ids and self.header_attachment_ids[0])
            if attachment:
                media_type = self.header_type
                # Upload to Meta and use media ID for reliable delivery
                media_id = header_media_id or self.account_id._upload_media_for_sending(attachment)
                media_param = {
                    'type': media_type,
                    media_type: {'id': media_id},
                }
                if media_type == 'document':
                    media_param[media_type]['filename'] = attachment.name or 'document'
                components.append({
                    'type': 'header',
                    'parameters': [media_param],
                })

        elif self.header_type == 'text' and re.search(r'\{\{\d+\}\}', self.header_text or ''):
            # Text header with a dynamic variable ({{1}}). Meta supports exactly
            # one variable in a text header, numbered 1.
            components.append({
                'type': 'header',
                'parameters': [{
                    'type': 'text',
                    'text': self._resolve_variable_value('header', 1, variable_values),
                }],
            })

        elif self.header_type == 'location':
            components.append({
                'type': 'header',
                'parameters': [{
                    'type': 'location',
                    'location': {
                        'latitude': str(self.location_latitude or 0),
                        'longitude': str(self.location_longitude or 0),
                        'name': self.location_name or '',
                        'address': self.location_address or '',
                    },
                }],
            })

        # -- Body component --
        body_vars = re.findall(r'\{\{(\d+)\}\}', self.body or '')
        if body_vars:
            # We ONLY send parameters that are actually referenced in the text
            positions = sorted(set([int(p) for p in body_vars]))
            components.append({
                'type': 'body',
                'parameters': [{
                    'type': 'text',
                    'text': self._resolve_variable_value('body', pos, variable_values),
                } for pos in positions],
            })

        # -- Limited Time Offer component --
        # Meta API requires this component to always be present for LTO templates.
        # Parameter type MUST be 'limited_time_offer' with 'expiration_time_ms' in milliseconds.
        # Expiration time is read directly from self.lto_expiration_time (stored on template).
        if self.template_type == 'limited_time_offer':
            lto_params = []
            if self.lto_has_expiration and self.lto_expiration_time:
                # Convert Odoo Datetime (seconds) → Facebook API milliseconds
                lto_params.append({
                    'type': 'limited_time_offer',
                    'limited_time_offer': {
                        'expiration_time_ms': int(self.lto_expiration_time.timestamp() * 1000),
                    },
                })
            components.append({
                'type': 'limited_time_offer',
                'parameters': lto_params,
            })

        # -- Button components --
        if self.template_type == 'limited_time_offer':
            for btn_param in button_params:
                components.append({
                    'type': 'button',
                    'sub_type': btn_param.get('sub_type', 'quick_reply'),
                    'index': str(btn_param.get('index', 0)),
                    'parameters': btn_param.get('parameters', []),
                })

        # -- Dynamic URL button components --
        # Static buttons are rendered by Meta directly from the approved
        # template and need no runtime parameters. A URL button whose link
        # contains a placeholder ({{1}}) needs its dynamic suffix supplied here.
        for idx, btn in enumerate(self.button_ids.sorted('sequence')):
            if btn.type == 'url' and re.search(r'\{\{\d+\}\}', btn.url or ''):
                btn_var = btn.variable_ids.filtered(
                    lambda v: v.component == 'button'
                )[:1]
                val = ''
                if btn_var:
                    comp_vals = variable_values.get('button', {})
                    val = (comp_vals.get(btn_var.position)
                           or comp_vals.get(str(btn_var.position))
                           or btn_var.sample_value or '')
                components.append({
                    'type': 'button',
                    'sub_type': 'url',
                    'index': str(idx),
                    'parameters': [{
                        'type': 'text',
                        'text': str(val or ''),
                    }],
                })

        return components

    def _build_carousel_send_components(self, variable_values):
        """Build components array for carousel template sending.

        Meta API expects a single CAROUSEL component with cards, each card
        containing its own header, body, and button components.

        :return: List of component dicts (single carousel component)
        :rtype: list
        """
        components = []

        # -- Template-level Body component --
        # Some carousel templates have a top-level intro body with variables
        template_body_vars = re.findall(r'\{\{(\d+)\}\}', self.body or '')
        if template_body_vars:
            positions = sorted(set([int(p) for p in template_body_vars]))
            components.append({
                'type': 'body',
                'parameters': [{
                    'type': 'text',
                    'text': self._resolve_variable_value('body', pos, variable_values),
                } for pos in positions],
            })

        cards = []
        for card_idx, card in enumerate(self.carousel_card_ids.sorted('sequence')):
            card_components = []

            # Card header (media)
            if card.header_attachment_ids:
                attachment = card.header_attachment_ids[0]
                mimetype = attachment.mimetype or ''
                if 'video' in mimetype:
                    media_type = 'video'
                else:
                    media_type = 'image'
                card_components.append({
                    'type': 'header',
                    'parameters': [{
                        'type': media_type,
                        media_type: {
                            'link': self._get_attachment_public_url(attachment),
                        },
                    }],
                })

            # Card body variables
            card_body_vars = re.findall(r'\{\{(\d+)\}\}', card.body or '')
            card_var_key = f'card_{card_idx}_body'
            if card_body_vars:
                positions = sorted(set([int(p) for p in card_body_vars]))
                body_params = []
                for pos in positions:
                    val = variable_values.get(card_var_key, {}).get(pos)
                    if not val:
                        card_var_rec = card.variable_ids.filtered(
                            lambda v: v.component == 'body' and v.position == pos
                        )
                        if card_var_rec:
                            val = card_var_rec[0].sample_value
                    body_params.append({
                        'type': 'text',
                        'text': str(val) if val else f'val_{pos}',
                    })
                card_components.append({
                    'type': 'body',
                    'parameters': body_params,
                })

            # Card buttons — dynamic URL buttons need a runtime parameter for
            # their suffix. Static buttons are rendered by Meta directly from
            # the approved template.
            for btn_idx, btn in enumerate(card.button_ids.sorted('sequence')):
                if btn.type == 'url' and re.search(r'\{\{\d+\}\}', btn.url or ''):
                    btn_var = btn.variable_ids.filtered(
                        lambda v: v.component == 'button'
                    )[:1]
                    val = ''
                    if btn_var:
                        comp_vals = variable_values.get(f'card_{card_idx}_button', {})
                        val = (comp_vals.get(btn_var.position)
                               or comp_vals.get(str(btn_var.position))
                               or btn_var.sample_value or '')
                    card_components.append({
                        'type': 'button',
                        'sub_type': 'url',
                        'index': str(btn_idx),
                        'parameters': [{
                            'type': 'text',
                            'text': str(val or ''),
                        }],
                    })

            cards.append({
                'card_index': card_idx,
                'components': card_components,
            })

        if cards:
            components.append({
                'type': 'carousel',
                'cards': cards,
            })
        return components

    def _build_components_for_approval(self):
        """Build the components array for template submission to Meta.

        Handles all template types: standard, carousel, authentication, limited_time_offer.
        Constructs header, body, footer, and buttons with example values for review.

        :return: List of component dicts
        :rtype: list
        """
        self.ensure_one()

        if self.template_type == 'authentication':
            return self._build_auth_approval_components()
        if self.template_type == 'carousel':
            return self._build_carousel_approval_components()

        components = []

        # -- Header component --
        if self.header_type == 'text':
            header_comp = {
                'type': 'HEADER',
                'format': 'TEXT',
                'text': self.header_text or '',
            }
            # Meta requires an example value for a text header that uses a variable.
            if re.search(r'\{\{\d+\}\}', self.header_text or ''):
                header_var = self.variable_ids.filtered(
                    lambda v: v.component == 'header'
                )[:1]
                header_comp['example'] = {
                    'header_text': [header_var.sample_value or 'example'],
                }
            components.append(header_comp)
        elif self.header_type in ('image', 'video', 'document'):
            header_comp = {
                'type': 'HEADER',
                'format': self.header_type.upper(),
            }
            if self.header_attachment_ids:
                handle = self._upload_attachment_to_meta(self.header_attachment_ids[0])
                header_comp['example'] = {
                    'header_handle': [handle],
                }
            components.append(header_comp)
        elif self.header_type == 'location':
            components.append({
                'type': 'HEADER',
                'format': 'LOCATION',
            })

        # -- Body component --
        body_comp = {
            'type': 'BODY',
            'text': self.body or '',
        }
        body_vars = self.variable_ids.filtered(
            lambda v: v.component == 'body'
        ).sorted('position')
        if body_vars:
            body_comp['example'] = {
                'body_text': [[v.sample_value or 'example' for v in body_vars]],
            }
        components.append(body_comp)

        # -- Footer component --
        if self.footer:
            components.append({
                'type': 'FOOTER',
                'text': self.footer,
            })

        # -- Buttons component --
        if self.button_ids:
            components.append(self._build_buttons_approval_component(self.button_ids))

        # -- Limited Time Offer component --
        if self.template_type == 'limited_time_offer' and self.lto_text:
            components.append({
                'type': 'LIMITED_TIME_OFFER',
                'limited_time_offer': {
                    'text': self.lto_text,
                    'has_expiration': self.lto_has_expiration,
                },
            })

        return components

    def _build_auth_approval_components(self):
        """Build components for authentication template approval.

        Authentication templates have a special structure per Meta API:
        - BODY with add_security_recommendation flag
        - FOOTER with code_expiration_minutes
        - BUTTONS with OTP button type

        :return: List of component dicts
        :rtype: list
        """
        components = []

        # Body
        body_comp = {
            'type': 'BODY',
            'add_security_recommendation': bool(self.auth_add_security_text),
        }
        components.append(body_comp)

        # Footer with code expiration
        if self.auth_code_expiry_minutes:
            components.append({
                'type': 'FOOTER',
                'code_expiration_minutes': self.auth_code_expiry_minutes,
            })

        # OTP Button
        otp_type = (self.auth_otp_type or 'copy_code').upper()
        components.append({
            'type': 'BUTTONS',
            'buttons': [{
                'type': 'OTP',
                'otp_type': otp_type,
            }],
        })

        return components

    def _build_carousel_approval_components(self):
        """Build components for carousel template approval.

        Carousel templates have a body component at the template level,
        then a CAROUSEL component containing cards with their own components.

        :return: List of component dicts
        :rtype: list
        """
        components = []

        # Template-level body
        if self.body:
            body_comp = {
                'type': 'BODY',
                'text': self.body,
            }
            body_vars = self.variable_ids.filtered(
                lambda v: v.component == 'body'
            ).sorted('position')
            if body_vars:
                body_comp['example'] = {
                    'body_text': [[v.sample_value or 'example' for v in body_vars]],
                }
            components.append(body_comp)

        # Carousel cards
        cards = []
        for card in self.carousel_card_ids.sorted('sequence'):
            card_components = []

            # Card header
            if card.header_attachment_ids:
                mimetype = card.header_attachment_ids[0].mimetype or ''
                media_format = 'VIDEO' if 'video' in mimetype else 'IMAGE'
                handle = self._upload_attachment_to_meta(card.header_attachment_ids[0])
                card_header = {
                    'type': 'HEADER',
                    'format': media_format,
                    'example': {
                        'header_handle': [handle],
                    },
                }
                card_components.append(card_header)

            # Card body
            if card.body:
                card_body = {
                    'type': 'BODY',
                    'text': card.body,
                }
                card_vars = card.variable_ids.filtered(
                    lambda v: v.component == 'body'
                ).sorted('position')
                if card_vars:
                    card_body['example'] = {
                        'body_text': [[v.sample_value or 'example' for v in card_vars]],
                    }
                card_components.append(card_body)

            # Card buttons
            if card.button_ids:
                card_components.append(
                    self._build_buttons_approval_component(card.button_ids)
                )

            cards.append({
                'components': card_components,
            })

        if cards:
            components.append({
                'type': 'CAROUSEL',
                'cards': cards,
            })

        return components

    def _build_buttons_approval_component(self, button_ids):
        """Build a BUTTONS component for template approval from button records.

        :param recordset button_ids: wa.template.button records
        :return: BUTTONS component dict
        :rtype: dict
        """
        buttons = []
        for btn in button_ids.sorted('sequence'):
            if btn.type == 'quick_reply':
                buttons.append({
                    'type': 'QUICK_REPLY',
                    'text': btn.text,
                })
            elif btn.type == 'url':
                btn_dict = {
                    'type': 'URL',
                    'text': btn.text,
                    'url': btn.url or '',
                }
                # A URL with a placeholder ({{1}}) is a dynamic-suffix button and
                # Meta requires a full example URL with the placeholder filled in.
                if re.search(r'\{\{\d+\}\}', btn.url or ''):
                    btn_var = btn.variable_ids.filtered(
                        lambda v: v.component == 'button'
                    )[:1]
                    sample = btn_var.sample_value or 'example'
                    btn_dict['example'] = [
                        re.sub(r'\{\{\d+\}\}', sample, btn.url or '')
                    ]
                buttons.append(btn_dict)
            elif btn.type == 'phone_number':
                buttons.append({
                    'type': 'PHONE_NUMBER',
                    'text': btn.text,
                    'phone_number': btn.phone_number or '',
                })
            elif btn.type == 'copy_code':
                btn_dict = {
                    'type': 'COPY_CODE',
                    'example': [btn.copy_code_example or ''],
                }
                buttons.append(btn_dict)
            elif btn.type == 'flow':
                buttons.append({
                    'type': 'FLOW',
                    'text': btn.text,
                    'flow_id': btn.flow_id or '',
                })
        return {
            'type': 'BUTTONS',
            'buttons': buttons,
        }

    # -------------------------------------------------------------------------
    # ACTIONS
    # -------------------------------------------------------------------------
    def action_submit_for_approval(self):
        """Submit the template to Meta for review and approval.

        POST /{waba_id}/message_templates with the template definition.
        On success, stores the meta_id and sets state to 'pending'.
        """
        self.ensure_one()
        if self.state not in ('draft', 'rejected'):
            raise UserError(
                _('Only draft or rejected templates can be submitted for approval.')
            )
        if not self.account_id:
            raise UserError(_('Please select a WhatsApp account first.'))
        if self.template_type == 'limited_time_offer':
            self._check_lto_requirements()

        # Validate media size before submitting/uploading
        self._check_media_size_requirements()

        components = self._build_components_for_approval()

        payload = {
            'name': self.name,
            'category': self.category.upper(),
            'language': self.language or 'en',
            'components': components,
        }

        result = self.account_id._api_call(
            f'/{self.account_id.waba_id}/message_templates',
            method='POST',
            json_data=payload,
        )

        self.write({
            'meta_id': result.get('id', ''),
            'state': 'pending',
        })

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Template Submitted'),
                'message': _('Template "%s" has been submitted for approval.', self.name),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_delete_from_meta(self):
        """Delete the template from Meta and reset to draft.

        DELETE /{waba_id}/message_templates?name={name}
        """
        self.ensure_one()
        if not self.meta_id:
            raise UserError(_('This template has no Meta Template ID.'))

        self.account_id._api_call(
            f'/{self.account_id.waba_id}/message_templates?name={self.name}',
            method='DELETE',
        )

        self.write({
            'state': 'draft',
            'meta_id': False,
        })

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Template Deleted'),
                'message': _('Template "%s" has been deleted from Meta.', self.name),
                'type': 'warning',
                'sticky': False,
            },
        }

    def action_check_status(self):
        """Manually check template status and quality from Meta.

        GET /{meta_id}?fields=status,quality_score,rejected_reason
        """
        self.ensure_one()
        if not self.meta_id:
            raise UserError(_('This template has no Meta Template ID.'))

        state_map = {
            'APPROVED': 'approved',
            'PENDING': 'pending',
            'REJECTED': 'rejected',
            'PAUSED': 'paused',
            'DISABLED': 'disabled',
        }

        result = self.account_id._api_call(
            f'/{self.meta_id}?fields=status,quality_score,rejected_reason',
        )

        meta_status = (result.get('status') or '').upper()
        new_state = state_map.get(meta_status, self.state)

        vals = {'state': new_state}

        quality = result.get('quality_score')
        if quality:
            q_map = {'GREEN': 'high', 'YELLOW': 'medium', 'RED': 'low'}
            # Meta may return quality_score as a dict (e.g. {'score': 'GREEN'}) or string
            if isinstance(quality, dict):
                quality_val = (quality.get('score') or quality.get('value') or '').upper()
            else:
                quality_val = str(quality).upper()
            vals['quality_score'] = q_map.get(quality_val, 'unknown')

        rejected_reason = result.get('rejected_reason')
        if rejected_reason:
            vals['reject_reason'] = rejected_reason

        self.write(vals)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Status Updated'),
                'message': _('Template status: %s', new_state),
                'type': 'success',
                'sticky': False,
            },
        }

    # -------------------------------------------------------------------------
    # CRON METHODS
    # -------------------------------------------------------------------------
    def _cron_sync_status(self):
        """Synchronize template approval status from Meta.

        Searches for templates in 'pending' state and checks their current
        status via GET /{meta_id}.
        """
        state_map = {
            'APPROVED': 'approved',
            'PENDING': 'pending',
            'REJECTED': 'rejected',
            'PAUSED': 'paused',
            'DISABLED': 'disabled',
        }

        pending_templates = self.search([('state', '=', 'pending'), ('meta_id', '!=', False)])
        for template in pending_templates:
            try:
                result = template.account_id._api_call(
                    f'/{template.meta_id}?fields=status,rejected_reason',
                )
                meta_status = (result.get('status') or '').upper()
                new_state = state_map.get(meta_status, 'pending')
                vals = {'state': new_state}
                if new_state == 'rejected':
                    vals['reject_reason'] = result.get('rejected_reason', '')
                template.write(vals)
            except UserError as e:
                _logger.warning(
                    'Failed to sync status for template %s (ID: %s): %s',
                    template.name, template.meta_id, e,
                )

    def _cron_refresh_quality(self):
        """Refresh quality scores for approved templates.

        Searches for approved templates and updates their quality_score
        via GET /{meta_id}?fields=quality_score.
        """
        quality_map = {
            'HIGH': 'high',
            'MEDIUM': 'medium',
            'LOW': 'low',
        }

        approved_templates = self.search([('state', '=', 'approved'), ('meta_id', '!=', False)])
        for template in approved_templates:
            try:
                result = template.account_id._api_call(
                    f'/{template.meta_id}?fields=quality_score',
                )
                meta_quality = (result.get('quality_score', {}).get('score') or '').upper()
                template.quality_score = quality_map.get(meta_quality, 'unknown')
            except UserError as e:
                _logger.warning(
                    'Failed to refresh quality for template %s (ID: %s): %s',
                    template.name, template.meta_id, e,
                )
