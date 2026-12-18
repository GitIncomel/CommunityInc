from pkg_resources import require
import base64
import csv
import io
import json
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WaContactGroup(models.Model):
    _name = 'wa.contact.group'
    _description = 'WhatsApp Contact Group'
    _order = 'name'

    # -------------------------------------------------------------------------
    # FIELDS
    # -------------------------------------------------------------------------
    name = fields.Char(required=True)
    description = fields.Text(string="Description", required=False)
    contact_ids = fields.Many2many(
        'wa.contact',
        'wa_contact_group_rel',
        'group_id',
        'contact_id',
    )
    contact_count = fields.Integer(
        compute='_compute_contact_count',
        store=True,
    )
    color = fields.Integer()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
    )
    excel_file = fields.Binary(string='Upload Excel/CSV', help="Format for excel file: name|phone|email")
    excel_file_name = fields.Char(string='Excel File Name')

    # -------------------------------------------------------------------------
    # COMPUTE METHODS
    # -------------------------------------------------------------------------
    @api.depends('contact_ids')
    def _compute_contact_count(self):
        for record in self:
            record.contact_count = len(record.contact_ids)

    # -------------------------------------------------------------------------
    # ACTION METHODS
    # -------------------------------------------------------------------------
    def action_import_excel(self):
        self.ensure_one()
        if not self.excel_file:
            raise UserError(_("Please upload an Excel or CSV file."))
        
        file_data = base64.b64decode(self.excel_file)
        filename = (self.excel_file_name or '').lower()

        if filename.endswith('.xlsx') or filename.endswith('.xls'):
            rows = self._parse_excel(file_data)
        elif filename.endswith('.csv'):
            rows = self._parse_csv(file_data)
        else:
            raise UserError(_("Unsupported file format. Please upload CSV or Excel (.xlsx) file."))

        if not rows:
            raise UserError(_("No data found in file."))

        created = 0
        updated = 0
        skipped = 0
        errors = []

        WaContact = self.env['wa.contact']

        for idx, row in enumerate(rows, start=2):
            name = row.get('name', '').strip()
            phone = (row.get('phone') or '').strip()
            email = (row.get('email') or '').strip()

            if not phone:
                skipped += 1
                errors.append(f"Row {idx}: Missing phone number")
                continue

            # Validate and format phone
            phone = self._format_phone(phone)
            if not phone:
                skipped += 1
                errors.append(f"Row {idx}: Invalid phone number")
                continue

            if not name:
                name = phone

           
            # Find existing
            existing = WaContact.search([('phone', '=', phone)], limit=1)
            vals = {
                'name': name,
                'phone': phone,
                'email': email,
            }
           
            if existing:
                existing.write(vals)
                updated += 1
                contact = existing
            else:
                contact = WaContact.create(vals)
                created += 1

            # Add to group
            if contact:
                self.write({'contact_ids': [(4, contact.id)]})

        summary = _(
            "Import complete:\n"
            "- Created: %(created)s\n"
            "- Updated: %(updated)s\n"
            "- Skipped: %(skipped)s",
            created=created, updated=updated, skipped=skipped,
        )
        if errors:
            summary += "\n\nErrors:\n" + "\n".join(errors[:20])
            if len(errors) > 20:
                summary += f"\n... and {len(errors) - 20} more"
        
        # Clear the file after import
        self.write({
            'excel_file': False,
            'excel_file_name': False,
        })
        
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Import Status"),
                'message': summary,
                'type': 'success' if (created > 0 or updated > 0) else 'danger',
                'sticky': True,
            }
        }

    def _parse_csv(self, file_data):
        rows = []
        try:
            text = file_data.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = file_data.decode('latin-1')
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            # Normalize keys to lowercase
            rows.append({k.strip().lower(): v.strip() if v else '' for k, v in row.items()})
        return rows

    def _parse_excel(self, file_data):
        try:
            import openpyxl
        except ImportError:
            raise UserError(_("Please install the 'openpyxl' Python library to import Excel files."))
        rows = []
        wb = openpyxl.load_workbook(io.BytesIO(file_data), read_only=True)
        ws = wb.active
        headers = None
        for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
            if row_idx == 0:
                headers = [str(h).strip().lower() if h else f'col_{i}' for i, h in enumerate(row)]
                continue
            if not any(row):
                continue
            row_dict = {}
            for i, val in enumerate(row):
                if i < len(headers):
                    row_dict[headers[i]] = str(val).strip() if val is not None else ''
            rows.append(row_dict)
        return rows

    def _format_phone(self, phone):
        """Format phone to E.164 using phonenumbers library."""
        if not phone:
            return ''
        # Remove common separators
        phone = phone.replace(' ', '').replace('-', '').replace('(', '').replace(')', '')
        if not phone.startswith('+'):
            # Assume it's already in some format - try to add +
            if phone.startswith('00'):
                phone = '+' + phone[2:]
            elif len(phone) > 10:
                phone = '+' + phone
        try:
            import phonenumbers
            parsed = phonenumbers.parse(phone, None)
            if phonenumbers.is_valid_number(parsed):
                return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
        except Exception:
            pass
        # Fallback: return as-is if starts with +
        if phone.startswith('+') and len(phone) >= 10:
            return phone
        return ''
