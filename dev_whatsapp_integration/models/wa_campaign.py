import json
import logging
import pytz
from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class WaCampaign(models.Model):
    _name = 'wa.campaign'
    _description = 'WhatsApp Campaign'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc'

    name = fields.Char(required=True, tracking=True)
    account_id = fields.Many2one(
        'wa.account',
        required=True,
        domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)],
    )
    template_id = fields.Many2one(
        'wa.template',
        required=True,
        domain="[('state', '=', 'approved'), ('account_id', '=', account_id), ('model_id.model', '=', 'res.partner')]",
    )
    state = fields.Selection(
        [
            ('draft', 'Draft'),
            ('scheduled', 'Scheduled'),
            ('sending', 'Sending'),
            ('paused', 'Paused'),
            ('done', 'Done'),
            ('cancelled', 'Cancelled'),
        ],
        default='draft',
        tracking=True,
    )
    audience_type = fields.Selection(
        [
            ('odoo_contacts', 'Odoo Contacts'),
            ('marketing_groups', 'Marketing Groups'),
            ('import_file', 'Import File'),
            ('combined', 'Combined'),
        ],
        default='odoo_contacts',
    )
    contact_selection = fields.Selection(
        [
            ('select_all', 'Select All'),
            ('filter', 'Filter'),
        ],
        string="Contact Selection",
        default='select_all',
    )
    partner_ids = fields.Many2many('res.partner')
    partner_domain = fields.Char(string="Partner Filter Domain", default='[]')
    use_domain = fields.Boolean()
    contact_group_ids = fields.Many2many('wa.contact.group')
    import_file = fields.Binary(string='Upload Excel/CSV', help="Format for excel file: name|phone|email")
    import_filename = fields.Char()
    send_mode = fields.Selection(
        [
            ('immediate', 'Send Now'),
            ('scheduled', 'Scheduled'),
        ],
        default='immediate',
    )
    scheduled_date = fields.Datetime()
    timezone = fields.Selection(
        selection='_tz_get',
        string="Timezone",
        default=lambda self: self.env.user.tz or 'UTC',
    )
    scheduled_date_display = fields.Char(compute='_compute_scheduled_display')
    
    use_send_window = fields.Boolean()
    window_start = fields.Float(default=9.0, string="Window Start (hour)")
    window_end = fields.Float(default=21.0, string="Window End (hour)")
    send_rate = fields.Integer(default=40, string="Messages/Second")
    batch_size = fields.Integer(default=300)
    recipient_ids = fields.One2many('wa.campaign.recipient', 'campaign_id')
    recipient_count = fields.Integer(compute='_compute_stats', store=True)
    sent_count = fields.Integer(compute='_compute_stats', store=True)
    delivered_count = fields.Integer(compute='_compute_stats', store=True)
    read_count = fields.Integer(compute='_compute_stats', store=True)
    failed_count = fields.Integer(compute='_compute_stats', store=True)
    pending_count = fields.Integer(compute='_compute_stats', store=True)
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
    )
    
    # LTO Support — expiration time is owned by the template, we mirror it here
    template_type = fields.Selection(related='template_id.template_type')
    lto_has_expiration = fields.Boolean(related='template_id.lto_has_expiration')
    lto_expiration_time = fields.Datetime(related='template_id.lto_expiration_time', readonly=True)

    # -------------------------------------------------------------------------
    # Timezone helpers
    # -------------------------------------------------------------------------

    @api.model
    def _tz_get(self):
        return [(tz, tz) for tz in sorted(pytz.common_timezones)]

    # -------------------------------------------------------------------------
    # Compute methods
    # -------------------------------------------------------------------------

    def _compute_scheduled_display(self):
        for campaign in self:
            if campaign.scheduled_date and campaign.timezone:
                tz = pytz.timezone(campaign.timezone)
                utc_dt = pytz.utc.localize(campaign.scheduled_date)
                local_dt = utc_dt.astimezone(tz)
                campaign.scheduled_date_display = local_dt.strftime('%b %d, %-I:%M %p')
            else:
                campaign.scheduled_date_display = False

  
    @api.depends('recipient_ids.status')
    def _compute_stats(self):
        for campaign in self:
            recipients = campaign.recipient_ids
            campaign.recipient_count = len(recipients)
            read = recipients.filtered(lambda r: r.status == 'read')
            delivered = recipients.filtered(lambda r: r.status == 'delivered')
            sent = recipients.filtered(lambda r: r.status == 'sent')
            
            campaign.read_count = len(read)
            campaign.delivered_count = len(delivered) + campaign.read_count
            campaign.sent_count = len(sent) + campaign.delivered_count
            campaign.failed_count = len(
                recipients.filtered(lambda r: r.status == 'failed')
            )
            campaign.pending_count = len(
                recipients.filtered(lambda r: r.status == 'pending')
            )

    # -------------------------------------------------------------------------
    # Audience preparation
    # -------------------------------------------------------------------------

    def _normalize_phone(self, phone):
        """Return a basic E.164-ish normalisation of *phone*."""
        if not phone:
            return False
        phone = phone.strip().replace(' ', '').replace('-', '').replace('(', '').replace(')', '')
        if not phone.startswith('+'):
            phone = '+' + phone
        return phone

    def _resolve_variable_values(self, template, record=None, raw_data=None):
        """Resolve template variable field mappings against *record* or *raw_data*.

        Returns a JSON string with the resolved values keyed by
        component:position.
        """
        values = {}
        if not template or not template.variable_ids:
            return json.dumps(values)
        for variable in template.variable_ids:
            key = f'{variable.component}:{variable.position}'
            val = False
            if record and variable.field_id:
                try:
                    val = record[variable.field_id.name]
                    if isinstance(val, models.BaseModel):
                        val = val.display_name or ''
                except Exception:
                    pass
            elif raw_data:
                # Try to find value in raw_data (from file import)
                # Check by field name
                if variable.field_id and variable.field_id.name in raw_data:
                    val = raw_data[variable.field_id.name]
                # Fallback to 'name' if it's the name field
                elif variable.field_id and variable.field_id.name == 'name' and 'name' in raw_data:
                    val = raw_data['name']
            
            values[key] = str(val or variable.sample_value or '')
        return json.dumps(values)

    def action_prepare_audience(self):
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_("Audience can only be prepared in Draft state."))

        # Remove existing recipients
        self.recipient_ids.unlink()

        phone_map = {}  # phone -> {vals}

        # --- Odoo Contacts ---
        if self.audience_type in ('odoo_contacts', 'combined'):
            partners = self.env['res.partner']
            if self.contact_selection == 'select_all':
                # Select all contacts that have a phone number
                partners = self.env['res.partner'].search([
                    ('phone', '!=', False),
                ])
            elif self.contact_selection == 'filter':
                domain = []
                if self.partner_domain:
                    try:
                        domain = eval(self.partner_domain)  # noqa: S307
                    except Exception as exc:
                        raise UserError(
                            _("Invalid partner domain: %s") % exc
                        ) from exc
                partners = self.env['res.partner'].search(domain)
            for partner in partners:
                phone = self._normalize_phone(partner.phone)
                if phone and phone not in phone_map:
                    phone_map[phone] = {
                        'partner_id': partner.id,
                        'name': partner.name,
                        'phone': phone,
                        'source_record': partner,
                    }

        # --- Marketing Groups ---
        if self.audience_type in ('marketing_groups', 'combined'):
            for group in self.contact_group_ids:
                if hasattr(group, 'contact_ids'):
                    for contact in group.contact_ids:
                        phone = self._normalize_phone(contact.phone)
                        if phone and phone not in phone_map:
                            phone_map[phone] = {
                                'contact_id': contact.id,
                                'name': contact.name,
                                'phone': phone,
                                'source_record': contact,
                            }

        # --- Import File ---
        if self.audience_type in ('import_file', 'combined'):
            if self.import_file:
                import base64
                import csv
                import io

                file_data = base64.b64decode(self.import_file)
                filename = (self.import_filename or '').lower()

                try:
                    if filename.endswith(('.xlsx', '.xls')):
                        # Excel file — parse with openpyxl
                        import openpyxl
                        wb = openpyxl.load_workbook(
                            io.BytesIO(file_data), read_only=True, data_only=True,
                        )
                        ws = wb.active
                        rows = ws.iter_rows(values_only=True)
                        # First row = headers
                        raw_headers = next(rows, None)
                        if not raw_headers:
                            raise UserError(_("The Excel file is empty."))
                        headers = [
                            str(h).strip().lower() if h else ''
                            for h in raw_headers
                        ]
                        for row in rows:
                            row_dict = dict(zip(headers, row))
                            phone = self._normalize_phone(
                                str(row_dict.get('phone') or '')
                            )
                            name = str(row_dict.get('name') or '')
                            if phone and phone not in phone_map:
                                phone_map[phone] = {
                                    'name': name,
                                    'phone': phone,
                                    'source_record': None,
                                    'raw_data': row_dict,
                                }
                        wb.close()
                    else:
                        # CSV file
                        decoded = file_data.decode('utf-8')
                        reader = csv.DictReader(io.StringIO(decoded))
                        for row in reader:
                            phone = self._normalize_phone(
                                row.get('phone') or ''
                            )
                            name = row.get('name', '')
                            if phone and phone not in phone_map:
                                phone_map[phone] = {
                                    'name': name,
                                    'phone': phone,
                                    'source_record': None,
                                    'raw_data': row,
                                }
                except UserError:
                    raise
                except Exception as exc:
                    raise UserError(
                        _("Failed to parse import file: %s") % exc
                    ) from exc

        if not phone_map:
            raise UserError(_("No valid phone numbers found in the selected audience."))

        # Create recipient records
        recipient_vals_list = []
        for phone, data in phone_map.items():
            source_record = data.pop('source_record', None)
            raw_data = data.pop('raw_data', None)
            variable_values = self._resolve_variable_values(
                self.template_id, source_record, raw_data
            )
            vals = {
                'campaign_id': self.id,
                'phone': data['phone'],
                'name': data.get('name', ''),
                'status': 'pending',
                'variable_values': variable_values,
            }
            if data.get('partner_id'):
                vals['partner_id'] = data['partner_id']
            if data.get('contact_id'):
                vals['contact_id'] = data['contact_id']
            recipient_vals_list.append(vals)

        self.env['wa.campaign.recipient'].create(recipient_vals_list)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Audience Prepared"),
                'message': _(
                    "%d unique recipients prepared (%d duplicates removed)."
                ) % (len(phone_map), 0),
                'type': 'success',
                'sticky': False,
            },
        }

    # -------------------------------------------------------------------------
    # State actions
    # -------------------------------------------------------------------------

    def action_send_now(self):
        self.ensure_one()
        if not self.recipient_ids:
            raise UserError(_("Please prepare the audience before sending."))
        self.write({'state': 'sending'})

    def action_schedule(self):
        self.ensure_one()
        if not self.recipient_ids:
            raise UserError(_("Please prepare the audience before scheduling."))
        return {
            'name': _('Schedule Campaign'),
            'type': 'ir.actions.act_window',
            'res_model': 'wa.campaign.schedule',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_campaign_id': self.id}
        }

    def action_reschedule(self):
        self.ensure_one()
        if self.state != 'scheduled':
            raise UserError(_("Only scheduled campaigns can be rescheduled."))
        return {
            'name': _('Reschedule Campaign'),
            'type': 'ir.actions.act_window',
            'res_model': 'wa.campaign.schedule',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_campaign_id': self.id,
                'default_timezone': self.timezone,
            },
        }

    def action_pause(self):
        self.ensure_one()
        self.write({'state': 'paused'})

    def action_resume(self):
        self.ensure_one()
        self.write({'state': 'sending'})

    def action_cancel(self):
        self.ensure_one()
        self.write({'state': 'cancelled'})

    def action_reset_draft(self):
        self.ensure_one()
        self.recipient_ids.unlink()
        self.write({'state': 'draft'})

    # -------------------------------------------------------------------------
    # Cron processing
    # -------------------------------------------------------------------------

    @api.model
    def _cron_process(self):
        """Main cron job: activate scheduled campaigns and send pending
        messages in batches."""
        now = fields.Datetime.now()

        # Activate scheduled campaigns whose time has arrived
        scheduled = self.search([
            ('state', '=', 'scheduled'),
            ('scheduled_date', '<=', now),
        ])
        if scheduled:
            scheduled.write({'state': 'sending'})
            _logger.info(
                "Activated %d scheduled campaign(s): %s",
                len(scheduled),
                scheduled.mapped('name'),
            )

        # Process campaigns that are in "sending" state
        sending = self.search([('state', '=', 'sending')])
        for campaign in sending:
            try:
                campaign._process_sending_batch(now)
            except Exception:
                _logger.exception(
                    "Error processing campaign %s (id=%d)",
                    campaign.name,
                    campaign.id,
                )

    def _process_sending_batch(self, now):
        """Send one batch of messages for this campaign."""
        self.ensure_one()

        # --- Send window check ---
        if self.use_send_window:
            tz = pytz.timezone(self.timezone or 'UTC')
            local_now = pytz.utc.localize(now).astimezone(tz)
            current_hour = local_now.hour + local_now.minute / 60.0
            if not (self.window_start <= current_hour < self.window_end):
                _logger.info(
                    "Campaign %s: outside send window (%.1f not in [%.1f, %.1f))",
                    self.name,
                    current_hour,
                    self.window_start,
                    self.window_end,
                )
                return

        # --- Fetch pending recipients ---
        recipients = self.env['wa.campaign.recipient'].search(
            [
                ('campaign_id', '=', self.id),
                ('status', '=', 'pending'),
            ],
            limit=self.batch_size or 300,
        )

        if not recipients:
            self.write({'state': 'done'})
            _logger.info("Campaign %s: all recipients processed, marked done.", self.name)
            return

        account = self.account_id
        template = self.template_id

        # Pre-upload header media once for the entire batch to avoid
        # re-uploading the same file for every recipient (causes cron timeout).
        header_media_id = None
        if template.header_type in ('image', 'video', 'document'):
            attachment = template.header_attachment_ids and template.header_attachment_ids[0]
            if attachment:
                header_media_id = account._upload_media_for_sending(attachment)

        cr = self.env.cr
        campaign_id = self.id
        campaign_name = self.name
        account_id = account.id
        template_id = template.id
        template_body = template.body or ''
        company_id = self.company_id.id

        for recipient in recipients:
            try:
                # Build the message payload from template + resolved variables
                payload = self._build_message_payload(template, recipient, header_media_id=header_media_id)

                # Send via the WhatsApp Cloud API
                endpoint = f'/{account.phone_number_id}/messages'
                response = account._api_call(endpoint, method='POST', json_data=payload)

                # Parse response
                if response and response.get('messages'):
                    wamid = response['messages'][0].get('id', '')
                    now_dt = fields.Datetime.now()
                    cr.execute("""
                        UPDATE wa_campaign_recipient
                        SET status = 'sent',
                            wamid = %s,
                            sent_at = %s,
                            write_date = %s,
                            write_uid = %s
                        WHERE id = %s
                    """, (wamid, now_dt, now_dt, self.env.uid, recipient.id))

                    # Create wa.message log record via SQL
                    model_id = self.env['ir.model'].sudo().search([('model', '=', 'wa.campaign')], limit=1).id
                    cr.execute("""
                        INSERT INTO wa_message
                            (wamid, account_id, direction, phone,
                                partner_id, contact_id, template_id,
                                campaign_id, res_model_id, res_id, message_type, body,
                                status, sent_at, company_id,
                                create_uid, create_date, write_uid, write_date)
                        VALUES (%s, %s, 'outbound', %s,
                                %s, %s, %s,
                                %s, %s, %s, 'template', %s,
                                'sent', %s, %s,
                                %s, %s, %s, %s)
                    """, (
                        wamid, account_id, recipient.phone,
                        recipient.partner_id.id or None,
                        recipient.contact_id.id or None,
                        template_id,
                        campaign_id, model_id, str(campaign_id), template_body,
                        now_dt, company_id,
                        self.env.uid, now_dt, self.env.uid, now_dt,
                    ))
                    _logger.info(
                        "Campaign %s (id=%d): sent to %s (wamid=%s)",
                        campaign_name, campaign_id, recipient.phone, wamid,
                    )
                else:
                    error_msg = json.dumps(response) if response else 'Empty response'
                    cr.execute("""
                        UPDATE wa_campaign_recipient
                        SET status = 'failed',
                            error_message = %s,
                            write_date = %s,
                            write_uid = %s
                        WHERE id = %s
                    """, (error_msg, now_dt, self.env.uid, recipient.id))
                    _logger.warning(
                        "Campaign %s (id=%d): failed to send to %s - %s",
                        campaign_name, campaign_id, recipient.phone, error_msg,
                    )
            except Exception as exc:
                _logger.exception(
                    "Campaign %s: failed to send to %s",
                    self.name,
                    recipient.phone,
                )
                cr.execute("""
                        UPDATE wa_campaign_recipient
                        SET status = 'failed',
                            error_message = %s,
                            write_date = %s,
                            write_uid = %s
                        WHERE id = %s
                    """, (str(exc)[:1000], now_dt, self.env.uid, recipient.id))
            cr.commit()
        
        self.env.invalidate_all()
        # Check if all recipients are now processed
        remaining = self.env['wa.campaign.recipient'].search_count([
            ('campaign_id', '=', self.id),
            ('status', '=', 'pending'),
        ])
        if remaining == 0:
            self.write({'state': 'done'})
            _logger.info("Campaign %s: all recipients processed, marked done.", self.name)

    def _build_message_payload(self, template, recipient, header_media_id=None):
        """Build the WhatsApp Cloud API message payload for a template
        message addressed to *recipient* using WaTemplate logic."""
        self.ensure_one()
        
        # Convert campaign's flat variables {"comp:pos": "val"} 
        # to WaTemplate's expected format {"comp": {pos: "val"}}
        variable_values = {}
        if recipient.variable_values:
            try:
                flat_vars = json.loads(recipient.variable_values)
                for key, val in flat_vars.items():
                    if ':' in key:
                        comp, pos = key.split(':')
                        if comp not in variable_values:
                            variable_values[comp] = {}
                        variable_values[comp][int(pos)] = val
            except Exception:
                _logger.error("Failed to parse recipient variables for %s", recipient.phone)

        # Utilize WaTemplate's robust payload builder to ensure:
        # 1. Correct components are included (header, body, buttons)
        # 2. Parameters are correctly sorted by index
        # 3. Component types are correctly mapped
        # LTO expiration is read automatically from template.lto_expiration_time
        payload = template._build_meta_payload(
            recipient.phone.lstrip('+'),
            variable_values=variable_values,
            header_media_id=header_media_id,
        )
        return payload
