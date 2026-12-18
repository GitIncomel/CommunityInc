import base64

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from markupsafe import Markup, escape


class WaChatterWizard(models.TransientModel):
    _name = 'wa.chatter.wizard'
    _description = 'Send WhatsApp from Chatter'

    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    res_model_id = fields.Many2one(
        'ir.model', string="Model", compute='_compute_res_model_id',
    )
    account_id = fields.Many2one(
        'wa.account', string="WhatsApp Account", required=True,
        default=lambda self: self.env.company.wa_default_account_id,
        domain=lambda self: [('state', '=', 'connected'), ('company_id', '=', self.env.company.id)],
    )
    template_id = fields.Many2one(
        'wa.template', string="Template", required=True,
        domain="[('state', '=', 'approved'), ('account_id', '=', account_id), ('model_id', '=', res_model_id)]",
    )
    phone = fields.Char(string="Phone", compute='_compute_phone', store=True, readonly=False)
    partner_id = fields.Many2one('res.partner', string="Recipient", compute='_compute_partner_id')
    variable_ids = fields.One2many('wa.chatter.wizard.variable', 'wizard_id', string="Variables")

    # Related fields for the wa_template_preview widget to read from
    template_type = fields.Selection(related='template_id.template_type')
    header_type = fields.Selection(related='template_id.header_type')
    header_text = fields.Char(related='template_id.header_text')
    body = fields.Text(related='template_id.body')
    footer = fields.Char(related='template_id.footer')
    state = fields.Selection(related='template_id.state', string="Template State")
    header_attachment_ids = fields.Many2many(related='template_id.header_attachment_ids')
    button_ids = fields.One2many(related='template_id.button_ids')
    carousel_card_ids = fields.One2many(related='template_id.carousel_card_ids')
    auth_otp_type = fields.Selection(related='template_id.auth_otp_type')
    auth_code_expiry_minutes = fields.Integer(related='template_id.auth_code_expiry_minutes')
    auth_add_security_text = fields.Boolean(related='template_id.auth_add_security_text')
    lto_text = fields.Char(related='template_id.lto_text')
    lto_has_expiration = fields.Boolean(related='template_id.lto_has_expiration')
    lto_expiration_time = fields.Datetime(related='template_id.lto_expiration_time', readonly=True)
    location_name = fields.Char(related='template_id.location_name')
    location_address = fields.Char(related='template_id.location_address')

    # Dynamic document header via report
    report_id = fields.Many2one(
        'ir.actions.report',
        string="PDF Report",
        domain="[('model', '=', res_model)]",
        help="Select a report to generate a PDF document and send it as "
             "the template document header.",
    )

    @api.depends('res_model')
    def _compute_res_model_id(self):
        IrModel = self.env['ir.model']
        for rec in self:
            if rec.res_model:
                rec.res_model_id = IrModel.search([('model', '=', rec.res_model)], limit=1)
            else:
                rec.res_model_id = False

    @api.depends('res_model', 'res_id')
    def _compute_partner_id(self):
        for rec in self:
            partner = False
            if rec.res_model and rec.res_id:
                record = rec.env[rec.res_model].browse(rec.res_id)
                if record.exists():
                    if rec.res_model == 'res.partner':
                        partner = record
                    elif hasattr(record, 'partner_id') and record.partner_id:
                        partner = record.partner_id
            rec.partner_id = partner

    @api.depends('res_model', 'res_id')
    def _compute_phone(self):
        for rec in self:
            phone = ''
            if rec.res_model and rec.res_id:
                record = rec.env[rec.res_model].browse(rec.res_id)
                if record.exists():
                    if hasattr(record, 'phone') and record.phone:
                        phone = record.phone
                    elif hasattr(record, 'partner_id') and record.partner_id:
                        phone = record.partner_id.phone or ''
            rec.phone = phone

    @api.onchange('template_id')
    def _onchange_template_id(self):
        self.variable_ids = [(5, 0, 0)]
        if not self.template_id:
            return

        resolved_vals = {}
        if self.res_model and self.res_id:
            resolved_vals = self.template_id.resolve_variables(self.res_model, self.res_id)
        vals = []
        def _get_var_vals(var, component_name=None):
            comp = component_name or var.component
            key = f"{comp}_{var.position}"
            
            val = {
                'variable_id': var.id,
                'component': comp,
                'position': var.position,
                'sample_value': var.sample_value or '',
            }
            resolved_val = resolved_vals.get(key)
            if resolved_val:
                val['value'] = resolved_val
            else:
                val['value'] = var.sample_value or ''
                
            return (0, 0, val)

        # Main template variables
        for var in self.template_id.variable_ids:
            vals.append(_get_var_vals(var))
        
        # Carousel card variables
        if self.template_id.template_type == 'carousel':
            for card_idx, card in enumerate(self.template_id.carousel_card_ids.sorted('sequence')):
                for var in card.variable_ids:
                    comp_name = f'card_{card_idx}_{var.component}'
                    vals.append(_get_var_vals(var, comp_name))

        self.variable_ids = vals

    def _generate_report_attachment(self):
        """Generate a PDF from the selected report and return an ir.attachment.

        :return: ir.attachment record with the generated PDF
        :rtype: recordset
        """
        self.ensure_one()
        if not self.report_id or not self.res_model or not self.res_id:
            return self.env['ir.attachment']

        record = self.env[self.res_model].browse(self.res_id)
        if not record.exists():
            return self.env['ir.attachment']

        pdf_content, content_type = self.report_id._render_qweb_pdf(
            self.report_id, record.ids,
        )
        if not pdf_content:
            raise UserError(
                _("Failed to generate the PDF report '%s'.", self.report_id.name)
            )

        # Build a meaningful filename
        rec_name = hasattr(record, 'name') and record.name or str(record.id)
        filename = '%s - %s.pdf' % (self.report_id.name, rec_name)

        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'type': 'binary',
            'datas': base64.b64encode(pdf_content),
            'mimetype': 'application/pdf',
            'res_model': self.res_model,
            'res_id': self.res_id,
        })
        return attachment

    def action_send(self):
        self.ensure_one()
        if not self.phone:
            raise UserError(_("No phone number found on this record."))

        # Build variable values dict
        variable_values = {}
        for var in self.variable_ids:
            comp = var.component or 'body'
            if comp not in variable_values:
                variable_values[comp] = {}
            # Use position as key (1-based from model constraint)
            variable_values[comp][var.position] = var.value or var.sample_value or ''

        # Generate report PDF as header attachment if selected
        header_attachment = None
        if (self.report_id
                and self.template_id.header_type == 'document'):
            header_attachment = self._generate_report_attachment()

        # Send the template
        self.template_id.send_to_phone(
            self.phone,
            variable_values=variable_values,
            header_attachment=header_attachment,
            res_model=self.res_model,
            res_id=self.res_id,
        )

        # Log in the chatter of the source record
        if self.res_model and self.res_id:
            record = self.env[self.res_model].browse(self.res_id)
            if record.exists() and hasattr(record, 'message_post'):
                html_body = Markup(
                        "WhatsApp template <b>%s</b> sent to <b>%s</b>"
                    ) % (escape(self.template_id.name), escape(self.phone)) 
                record.message_post(
                    body=html_body,
                    message_type='notification',
                    subtype_xmlid='mail.mt_note',
                )

        return {'type': 'ir.actions.act_window_close'}


class WaChatterWizardVariable(models.TransientModel):
    _name = 'wa.chatter.wizard.variable'
    _description = 'Chatter WhatsApp Wizard Variable'

    wizard_id = fields.Many2one('wa.chatter.wizard', ondelete='cascade')
    variable_id = fields.Many2one('wa.template.variable', string="Template Variable")
    component = fields.Char()
    position = fields.Integer()
    sample_value = fields.Char(string="Sample")
    value = fields.Char(string="Value", required=True)
