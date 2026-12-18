from odoo import models, fields, api, _
from odoo.exceptions import UserError


class WaChatTransferWizard(models.TransientModel):
    _name = 'wa.chat.transfer.wizard'
    _description = 'Transfer WhatsApp Chat'

    channel_id = fields.Many2one(
        'discuss.channel', string='Channel',
        required=True, readonly=True,
    )
    current_user_id = fields.Many2one(
        'res.users', string='Currently Assigned To',
    )
    new_user_id = fields.Many2one(
        'res.users', string='Transfer To',
        required=True,
        domain="[('share', '=', False)]",
        help='Select the internal user to transfer this chat to.',
    )
    note = fields.Text(
        string='Transfer Note',
        placeholder='Optional reason for transfer...',
        help='Optional note about why the chat is being transferred.',
    )

    def action_transfer(self):
        """Execute the chat transfer"""
        self.ensure_one()
        if not self.channel_id:
            raise UserError(_('No channel selected.'))
        if not self.new_user_id:
            raise UserError(_('Please select a user to transfer to.'))
        if self.new_user_id == self.current_user_id:
            raise UserError(_('Chat is already assigned to this user.'))

        self.channel_id.transfer_chat_to_user(self.new_user_id, self.note or '')
        return {'type': 'ir.actions.act_window_close'}
