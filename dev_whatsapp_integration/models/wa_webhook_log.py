import json
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

class WaWebhookLog(models.Model):
    _name = 'wa.webhook.log'
    _description = 'WhatsApp Webhook Log'
    _rec_name = 'create_date'
    _order = 'create_date desc'

    account_id = fields.Many2one('wa.account', string="Account", index=True)
    direction = fields.Selection(
        [('incoming', 'Incoming'), ('verify', 'Verification')],
        string="Type",
        readonly=True,
    )
    http_method = fields.Char(string="Method", readonly=True)
    status_code = fields.Integer(string="Response Code", readonly=True)
    headers = fields.Text(string="Request Headers", readonly=True)
    payload = fields.Text(string="Payload", readonly=True)
    response = fields.Text(string="Response", readonly=True)
    error = fields.Text(string="Error", readonly=True)
    ip_address = fields.Char(string="IP Address", readonly=True)
    state = fields.Selection(
        [('success', 'Success'), ('error', 'Error')],
        string="Status",
        readonly=True,
        default='success',
    )

    @api.autovacuum
    def _gc_webhook_logs(self):
        """Remove webhook logs older than 30 days."""
        limit_date = fields.Datetime.subtract(fields.Datetime.now(), days=30)
        self.sudo().search([('create_date', '<', limit_date)]).unlink()
