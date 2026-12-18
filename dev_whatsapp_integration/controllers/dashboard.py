import logging
from datetime import datetime, timedelta
from collections import defaultdict

from odoo import http, fields
from odoo.http import request

_logger = logging.getLogger(__name__)


class WaDashboardController(http.Controller):

    @http.route('/whatsapp/dashboard/data', type='jsonrpc', auth='user')
    def dashboard_data(self, date_from=None, date_to=None, date_range=None,
                       account_id=None, allowed_company_ids=None, **kw):
        """Return all dashboard data in one call."""
        WaMessage = request.env['wa.message']
        Channel = request.env['discuss.channel']

        # Date range
        date_to_obj = fields.Date.today()
        if date_to:
            date_to_obj = fields.Date.from_string(date_to)

        if date_range:
            date_from_obj = date_to_obj - timedelta(days=int(date_range))
        elif date_from:
            date_from_obj = fields.Date.from_string(date_from)
        else:
            date_from_obj = date_to_obj - timedelta(days=30)

        dt_from = datetime.combine(date_from_obj, datetime.min.time())
        dt_to = datetime.combine(date_to_obj, datetime.max.time())

        effective_company_ids = allowed_company_ids or request.env.context.get('allowed_company_ids') or [request.env.company.id]

        # Base message domain
        domain = [
            ('create_date', '>=', fields.Datetime.to_string(dt_from)),
            ('create_date', '<=', fields.Datetime.to_string(dt_to)),
            ('company_id', 'in', effective_company_ids),
        ]
        if account_id:
            domain.append(('account_id', '=', int(account_id)))

        messages = WaMessage.search(domain)

        # Categorize messages
        outbound = messages.filtered(lambda m: m.direction == 'outbound')
        inbound = messages.filtered(lambda m: m.direction == 'inbound')
        sent = outbound.filtered(lambda m: m.status in ('sent', 'delivered', 'read'))
        delivered = outbound.filtered(lambda m: m.status in ('delivered', 'read'))
        read = outbound.filtered(lambda m: m.status == 'read')
        failed = outbound.filtered(lambda m: m.status == 'failed')
        template_msgs = outbound.filtered(lambda m: m.template_id)
        freeform_msgs = outbound.filtered(lambda m: not m.template_id)

        # Active campaigns
        campaign_domain = domain + [('state', 'in', ['sending', 'scheduled'])]
        active_campaigns = request.env['wa.campaign'].search_count(campaign_domain)

        # ── Overview tiles ────────────────────────────────────
        tiles = {
            'total_sent': len(sent),
            'total_delivered': len(delivered),
            'total_read': len(read),
            'total_failed': len(failed),
            'delivery_rate': round(len(delivered) / len(sent) * 100, 1) if sent else 0,
            'read_rate': round(len(read) / len(delivered) * 100, 1) if delivered else 0,
            'active_campaigns': active_campaigns,
        }

        # ── Conversations ─────────────────────────────────────
        channel_domain = [
            ('channel_type', '=', 'whatsapp'),
            ('wa_account_id.company_id', 'in', effective_company_ids)
        ]
        if account_id:
            channel_domain.append(('wa_account_id', '=', int(account_id)))

        all_channels = Channel.search(channel_domain)
        active_channels = all_channels.filtered(lambda c: c.wa_window_open)
        new_channels = all_channels.filtered(
            lambda c: c.create_date and c.create_date >= dt_from)
        channel_messages = messages.filtered(lambda m: m.channel_id)
        total_channel_msgs = len(channel_messages)
        total_channels = len(all_channels)

        conversations = {
            'total': total_channels,
            'active': len(active_channels),
            'new_period': len(new_channels),
            'avg_messages': round(total_channel_msgs / total_channels, 1) if total_channels else 0,
        }

        # ── Message breakdown ─────────────────────────────────
        total_all = len(outbound) + len(inbound) or 1
        total_out = len(outbound) or 1
        message_breakdown = {
            'outbound': len(outbound),
            'inbound': len(inbound),
            'template': len(template_msgs),
            'freeform': len(freeform_msgs),
            'outbound_pct': round(len(outbound) / total_all * 100, 1),
            'inbound_pct': round(len(inbound) / total_all * 100, 1),
            'template_pct': round(len(template_msgs) / total_out * 100, 1) if outbound else 0,
            'freeform_pct': round(len(freeform_msgs) / total_out * 100, 1) if outbound else 0,
        }

        # ── Recent failures ───────────────────────────────────
        recent_failures = []
        failed_msgs = WaMessage.search(
            domain + [('status', '=', 'failed'), ('direction', '=', 'outbound')],
            limit=10, order='create_date desc',
        )
        for m in failed_msgs:
            recent_failures.append({
                'id': m.id,
                'date': fields.Datetime.to_string(m.create_date),
                'phone': m.phone or '',
                'template_name': m.template_id.name if m.template_id else False,
                'error_code': m.error_code or '',
                'error_message': m.error_message or '',
            })

        # ── Campaign data ─────────────────────────────────────
        campaign_summary, campaigns, campaign_comparison = self._build_campaign_data(dt_from, dt_to, effective_company_ids, account_id)

        # ── Template data ─────────────────────────────────────
        template_summary, templates, category_performance = self._build_template_data(effective_company_ids, account_id)

        return {
            'accounts': self._build_accounts_list(effective_company_ids),
            # Overview
            'tiles': tiles,
            'volume_data': self._build_volume_data(messages, date_from_obj, date_to_obj),
            'conversations': conversations,
            'message_breakdown': message_breakdown,
            'recent_failures': recent_failures,
            # Campaigns
            'campaign_summary': campaign_summary,
            'campaigns': campaigns,
            'campaign_comparison': campaign_comparison,
            # Templates
            'template_summary': template_summary,
            'templates': templates,
            'category_performance': category_performance,
        }

    # ── Helpers ───────────────────────────────────────────────

    def _build_accounts_list(self, company_ids):
        accounts = request.env['wa.account'].search([
            ('company_id', 'in', company_ids)
        ])
        return [{'id': a.id, 'name': a.name} for a in accounts]

    def _build_volume_data(self, messages, date_from, date_to):
        data = {}
        current = date_from
        while current <= date_to:
            data[str(current)] = {'sent': 0, 'delivered': 0, 'read': 0, 'failed': 0}
            current += timedelta(days=1)

        for msg in messages:
            if msg.direction != 'outbound':
                continue
            day = str(msg.create_date.date())
            if day not in data:
                continue
            status = msg.status
            if status in ('sent', 'delivered', 'read'):
                data[day]['sent'] += 1
            if status in ('delivered', 'read'):
                data[day]['delivered'] += 1
            if status == 'read':
                data[day]['read'] += 1
            if status == 'failed':
                data[day]['failed'] += 1

        labels = sorted(data.keys())
        return {
            'labels': labels,
            'datasets': {
                'sent': [data[d]['sent'] for d in labels],
                'delivered': [data[d]['delivered'] for d in labels],
                'read': [data[d]['read'] for d in labels],
                'failed': [data[d]['failed'] for d in labels],
            },
        }

    # ── Campaign tab ──────────────────────────────────────────

    def _build_campaign_data(self, dt_from, dt_to, company_ids, account_id=None):
        domain = [
            ('state', 'in', ['sending', 'done', 'scheduled']),
            ('create_date', '>=', fields.Datetime.to_string(dt_from)),
            ('create_date', '<=', fields.Datetime.to_string(dt_to)),
            ('company_id', 'in', company_ids),
        ]
        if account_id:
            domain.append(('account_id', '=', int(account_id)))

        campaigns_recs = request.env['wa.campaign'].search(domain, limit=20, order='create_date desc')

        table = []
        total_recipients = 0
        delivery_rates = []
        read_rates = []

        for c in campaigns_recs:
            dr = round(c.delivered_count / c.sent_count * 100, 1) if c.sent_count else 0
            rr = round(c.read_count / c.delivered_count * 100, 1) if c.delivered_count else 0
            table.append({
                'id': c.id,
                'name': c.name,
                'state': c.state,
                'template_name': c.template_id.name if c.template_id else '',
                'recipient_count': c.recipient_count,
                'sent_count': c.sent_count,
                'delivered_count': c.delivered_count,
                'read_count': c.read_count,
                'failed_count': c.failed_count,
                'delivery_rate': dr,
                'read_rate': rr,
            })
            total_recipients += c.recipient_count
            if c.sent_count:
                delivery_rates.append(dr)
            if c.delivered_count:
                read_rates.append(rr)

        summary = {
            'total_campaigns': len(campaigns_recs),
            'total_recipients': total_recipients,
            'avg_delivery_rate': round(
                sum(delivery_rates) / len(delivery_rates), 1
            ) if delivery_rates else 0,
            'avg_read_rate': round(
                sum(read_rates) / len(read_rates), 1
            ) if read_rates else 0,
        }

        # Top 10 for comparison chart
        top10 = sorted(table, key=lambda x: x['sent_count'], reverse=True)[:10]
        comparison = {
            'labels': [c['name'][:25] for c in top10],
            'delivered': [c['delivered_count'] for c in top10],
            'read': [c['read_count'] for c in top10],
            'failed': [c['failed_count'] for c in top10],
        }

        return summary, table, comparison

    # ── Template tab ──────────────────────────────────────────

    def _build_template_data(self, company_ids, account_id=None):
        Template = request.env['wa.template']
        domain = [('company_id', 'in', company_ids)]
        if account_id:
            domain.append(('account_id', '=', int(account_id)))
        all_templates = Template.search(domain)

        approved = all_templates.filtered(lambda t: t.state == 'approved')
        pending_rejected = all_templates.filtered(
            lambda t: t.state in ('pending', 'rejected'))

        # Quality distribution
        qd = {'high': 0, 'medium': 0, 'low': 0, 'unknown': 0}
        for t in approved:
            q = t.quality_score or 'unknown'
            if q in qd:
                qd[q] += 1

        # Template table (top 20 by usage)
        table = []
        total_usage = 0
        for t in approved:
            dr = round(t.total_delivered / t.total_sent * 100, 1) if t.total_sent else 0
            rr = round(t.total_read / t.total_delivered * 100, 1) if t.total_delivered else 0
            table.append({
                'id': t.id,
                'name': t.display_name or t.name,
                'category': t.category or '',
                'language': t.language or '',
                'quality': t.quality_score or 'unknown',
                'total_sent': t.total_sent,
                'total_delivered': t.total_delivered,
                'total_read': t.total_read,
                'delivery_rate': dr,
                'read_rate': rr,
            })
            total_usage += t.total_sent
        table.sort(key=lambda x: x['total_sent'], reverse=True)
        table = table[:20]

        summary = {
            'total': len(all_templates),
            'approved': len(approved),
            'pending_rejected': len(pending_rejected),
            'total_usage': total_usage,
            'quality_distribution': qd,
        }

        # Category performance
        cat_data = defaultdict(lambda: {
            'delivery_rates': [], 'read_rates': [], 'total_sent': 0,
        })
        for t in approved:
            cat = t.category or 'utility'
            cat_data[cat]['total_sent'] += t.total_sent
            if t.total_sent:
                cat_data[cat]['delivery_rates'].append(
                    t.total_delivered / t.total_sent * 100)
            if t.total_delivered:
                cat_data[cat]['read_rates'].append(
                    t.total_read / t.total_delivered * 100)

        category_performance = []
        for cat, d in sorted(cat_data.items()):
            category_performance.append({
                'category': cat,
                'avg_delivery_rate': round(
                    sum(d['delivery_rates']) / len(d['delivery_rates']), 1
                ) if d['delivery_rates'] else 0,
                'avg_read_rate': round(
                    sum(d['read_rates']) / len(d['read_rates']), 1
                ) if d['read_rates'] else 0,
                'total_sent': d['total_sent'],
            })

        return summary, table, category_performance

