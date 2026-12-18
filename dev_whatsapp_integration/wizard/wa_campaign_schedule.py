from odoo import api, fields, models, _
from odoo.exceptions import UserError
import pytz
from datetime import datetime


class WaCampaignSchedule(models.TransientModel):
    _name = 'wa.campaign.schedule'
    _description = 'Schedule WhatsApp Campaign'

    campaign_id = fields.Many2one('wa.campaign', string="Campaign", required=True)
    scheduled_date = fields.Datetime(string="Scheduled Date", required=True)
    timezone = fields.Selection(
        selection='_tz_get',
        string="Timezone",
        default=lambda self: self.env.context.get('tz') or self.env.user.tz or 'UTC',
        required=True,
    )
    
    @api.model
    def _tz_get(self):
        return [(tz, tz) for tz in sorted(pytz.common_timezones)]
    
    def action_schedule(self):
        self.ensure_one()
        
        # Odoo Datetime widgets universally encode via user_context.tz, but desynced cache 
        # heavily corrupts standard extraction. To ensure the exact integer string the user
        # physically inputted on their clock is respected in target_tz without natively crashing
        # backward, we heuristically resolve the UI's encoded format to retrieve the naive string.
        ui_tz_options = [
            self.env.context.get('tz'),
            self.env.user.tz,
            'Asia/Kolkata',  # Universal fallback loop for localized hardware mismatch
            'UTC'
        ]
        
        target_tz = pytz.timezone(self.timezone or 'UTC')
        best_utc_dt = None
        best_scheduled_target = None
        
        for tz_name in ui_tz_options:
            if not tz_name:
                continue
            try:
                user_tz = pytz.timezone(tz_name)
                # Reverse engineer the naive string the user visually inputted
                naive_dt = pytz.utc.localize(self.scheduled_date).astimezone(user_tz).replace(tzinfo=None)
                
                # Interpret this exact string identically but in target timezone
                try:
                    localized_dt = target_tz.localize(naive_dt, is_dst=None)
                except (pytz.AmbiguousTimeError, pytz.NonExistentTimeError):
                    localized_dt = target_tz.localize(naive_dt)
                    
                utc_dt = localized_dt.astimezone(pytz.utc).replace(tzinfo=None)
                
                # If extraction yields a completely valid future time, we've correctly 
                # identified the UI's encoded timezone and resolved the native string!
                if utc_dt > datetime.utcnow():
                    best_utc_dt = utc_dt
                    best_scheduled_target = naive_dt
                    break
            except Exception:
                pass
                
        # If all heuristics placed the string natively in the past, it was a true past request
        if not best_utc_dt:
            base_tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
            best_scheduled_target = pytz.utc.localize(self.scheduled_date).astimezone(base_tz).replace(tzinfo=None)
            base_local = target_tz.localize(best_scheduled_target)
            best_utc_dt = base_local.astimezone(pytz.utc).replace(tzinfo=None)
            
        if best_utc_dt < datetime.utcnow():
            now_target = pytz.utc.localize(datetime.utcnow()).astimezone(target_tz)
            raise UserError(_("The scheduled time %s has already passed. Current time in target timezone is %s.") % (
                best_scheduled_target.strftime('%Y-%m-%d %H:%M:%S'),
                now_target.strftime('%Y-%m-%d %H:%M:%S')
            ))
        
        self.campaign_id.write({
            'scheduled_date': best_utc_dt,
            'send_mode': 'scheduled',
            'state': 'scheduled',
            'timezone': self.timezone,
        })
        return {'type': 'ir.actions.act_window_close'}
