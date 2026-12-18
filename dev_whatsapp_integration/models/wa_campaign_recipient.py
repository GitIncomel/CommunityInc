from odoo import fields, models


class WaCampaignRecipient(models.Model):
    _name = 'wa.campaign.recipient'
    _description = 'Campaign Recipient'
    _order = 'id'

    campaign_id = fields.Many2one(
        'wa.campaign',
        required=True,
        ondelete='cascade',
    )
    partner_id = fields.Many2one('res.partner')
    contact_id = fields.Many2one('wa.contact')
    name = fields.Char()
    phone = fields.Char(required=True, index=True)
    status = fields.Selection(
        [
            ('pending', 'Pending'),
            ('sent', 'Sent'),
            ('delivered', 'Delivered'),
            ('read', 'Read'),
            ('failed', 'Failed'),
        ],
        default='pending',
        index=True,
    )
    wamid = fields.Char(string="WhatsApp Message ID", index=True)
    sent_at = fields.Datetime()
    delivered_at = fields.Datetime()
    read_at = fields.Datetime()
    error_message = fields.Text()
    variable_values = fields.Text(string="Resolved Variables (JSON)")
    company_id = fields.Many2one(
        'res.company', related='campaign_id.company_id', store=True,
    )
