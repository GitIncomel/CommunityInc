{
    'name': 'Advanced WhatsApp Integration | WhatsApp Bulk Campaign | WhatsApp Marketing | WhatsApp Live Chat',
    'version': '19.0.1.5',
    'category': 'Marketing',
    'summary': 'WhatsApp Integration WhatsApp Business Integration WhatsApp Business API Integration WhatsApp Cloud API Integration WhatsApp Business Cloud API WhatsApp Graph API Meta WhatsApp Integration WhatsApp Connector WhatsApp Module Multi Account WhatsApp Multi Number WhatsApp WhatsApp Bulk Messaging WhatsApp Bulk Send WhatsApp Bulk Campaign WhatsApp Mass Messaging WhatsApp Broadcast WhatsApp Newsletter WhatsApp Marketing Campaign WhatsApp Marketing Automation WhatsApp Drip Campaign WhatsApp Scheduler WhatsApp Template Builder WhatsApp Message Template WhatsApp Carousel Template WhatsApp Limited Time Offer Template WhatsApp Authentication OTP Template WhatsApp Approved Template WhatsApp Template Live Preview WhatsApp Live Chat WhatsApp Two Way Chat WhatsApp Inbox in Discuss WhatsApp Shared Inbox WhatsApp Multi-Agent Support WhatsApp Customer Service WhatsApp Helpdesk WhatsApp Chat to CRM Lead 24 Hour Reply Window Tracking WhatsApp Chat Transfer WhatsApp Auto Assignment WhatsApp Order Confirmation WhatsApp Payment Reminder WhatsApp OTP Notification WhatsApp Send from Chatter WhatsApp Analytics Dashboard WhatsApp Delivery Funnel WhatsApp Cost Report WhatsApp CRM Facebook Messenger Instagram Messenger WhatsApp bulk marketing WhatsApp bulk messages',
    'description': """
WhatsApp Integration for Odoo 19 connects your WhatsApp Business Cloud API account directly to Odoo so sales, support, and marketing teams chat with customers, send order updates, and run bulk campaigns without leaving the system. Connect one or several WhatsApp Business numbers and start messaging in minutes.

This app pairs the official WhatsApp Business Cloud API with a full marketing and conversation workspace inside Odoo. Build approved message templates with a live phone preview, send one-to-one or broadcast to thousands, and handle every incoming chat as a dedicated channel in Odoo Discuss with a live 24-hour reply-window countdown.

Key features:
- Connect multiple WhatsApp Business numbers with per-account credentials, a connection test, and per-account webhook URLs.
- Build Standard, Carousel, Limited Time Offer, and Authentication templates with a phone-mockup live preview and one-click approval submission.
- Map template variables to record values, with sample defaults for headers, body, and buttons.
- Run bulk WhatsApp campaigns from contacts, marketing groups, or imported CSV and Excel lists, with scheduling, timezone, send window, and rate control.
- Pause, resume, cancel, or reset a campaign, and track every recipient with timestamps and error details.
- Reply to incoming WhatsApp messages from Odoo Discuss with text, images, video, audio, documents, stickers, locations, and contacts.
- See a 24-hour reply-window countdown on every chat, with the composer switching to templates the moment it closes.
- Transfer a chat to another colleague with a note, auto-assign new chats to a team, invite users into a conversation, and set priority.
- Turn any WhatsApp conversation into a CRM lead with the full chat history saved on the lead.
- Read an analytics dashboard with delivery and read rates, a delivery funnel, top campaigns and templates, and cost breakdown by country.

How it works: to set up WhatsApp Integration in Odoo 19, install the module and add your WhatsApp Business account with the Meta Graph API credentials. Test the connection, copy the per-account webhook URL into Meta, and link as many WhatsApp Business numbers as you need.

To send messages, build a template, preview it on the phone mockup, and submit it for approval. Once approved, send the template from any record's chatter, from a one-to-one chat, or from a bulk campaign. Map variables to record values so every message is personalized.

To run a WhatsApp bulk marketing campaign in Odoo 19, pick the audience from contacts, marketing groups, or an imported list, set a send window with timezone and rate control, and start the send. Pause, resume, or cancel any time, and watch every recipient's delivery status update on its own row.

To handle inbound chats, open Odoo Discuss when a WhatsApp message arrives. Reply with media, watch the 24-hour reply window countdown, transfer the chat to a colleague, or convert the conversation into a CRM lead with the full history attached. The analytics dashboard tracks delivery, read, reply, and cost, all in one place.

Who it's for: sales, support, and marketing teams that talk to customers on WhatsApp and want every chat, template, campaign, and lead inside Odoo. Useful for ecommerce stores, D2C brands, service businesses, agencies, restaurants, salons, and multi-company groups running the WhatsApp Business platform.

Benefits:
- Send order confirmations, payment reminders, OTPs, and delivery updates without leaving Odoo.
- Reach thousands with approved templates while staying within WhatsApp rate and window limits.
- Keep every chat, contact, and lead linked together so the next agent has full context.
- Never miss the 24-hour reply window thanks to a per-chat countdown and template fallback.
- Measure marketing spend with a dashboard that shows delivery, read, reply, and cost by country.

Compatibility: works with Odoo 19 Community, Enterprise, and Odoo.sh, and with the Discuss, Contacts, and CRM Live Chat apps.

Install WhatsApp Integration for Odoo to handle every WhatsApp Business message, template, and campaign inside Odoo 19.
    """,
    'depends': ['base', 'mail', 'contacts', 'crm_livechat'],
    'external_dependencies': {
        'python': ['phonenumbers', 'openpyxl'],
    },
    'data': [
        # Security
        'security/wa_security.xml',
        'security/ir.model.access.csv',
        # Data
        'data/cron.xml',
        'wizard/wa_template_test_views.xml',
        'wizard/wa_compose_views.xml',
        'wizard/wa_template_add_variable_views.xml',
        'wizard/wa_campaign_schedule_views.xml',
        'wizard/wa_chatter_wizard_views.xml',
        # Views
        'views/wa_account_views.xml',
        'views/wa_template_carousel_card_view.xml',
        'views/wa_template_views.xml',
        'views/wa_template_button_views.xml',
        'views/wa_campaign_views.xml',
        'views/wa_message_views.xml',
        'views/wa_contact_views.xml',
        'views/wa_contact_group_views.xml',
        'views/res_config_settings_views.xml',
        'views/res_partner_views.xml',
        'views/wa_webhook_log_views.xml',
        'views/crm_lead_views.xml',
        # WhatsApp Chat Transfer
        'views/wa_chat_transfer_views.xml',
        # Menu (last so all actions exist)
        'views/menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'dev_whatsapp_integration/static/src/js/template_preview/wa_template_preview.js',
            'dev_whatsapp_integration/static/src/js/dashboard/wa_dashboard.js',
            'dev_whatsapp_integration/static/src/js/discuss/wa_channel_patch.js',
            'dev_whatsapp_integration/static/src/js/discuss/wa_composer_patch.js',
            'dev_whatsapp_integration/static/src/js/discuss/wa_thread_patch.js',
            'dev_whatsapp_integration/static/src/js/discuss/wa_template_panel.js',
            'dev_whatsapp_integration/static/src/js/discuss/wa_messaging_menu_patch.js',
            'dev_whatsapp_integration/static/src/js/discuss/wa_discuss_header_patch.js',
            'dev_whatsapp_integration/static/src/js/discuss/wa_transfer_action.js',
            'dev_whatsapp_integration/static/src/core/common/thread_action_patch.js',
            'dev_whatsapp_integration/static/src/xml/template_preview/wa_template_preview.xml',
            'dev_whatsapp_integration/static/src/xml/dashboard/wa_dashboard.xml',
            'dev_whatsapp_integration/static/src/xml/discuss/wa_channel.xml',
            'dev_whatsapp_integration/static/src/xml/discuss/wa_composer.xml',
            'dev_whatsapp_integration/static/src/xml/discuss/wa_template_panel.xml',
            'dev_whatsapp_integration/static/src/xml/discuss/wa_messaging_menu.xml',
            'dev_whatsapp_integration/static/src/xml/discuss/wa_discuss_header.xml',
            'dev_whatsapp_integration/static/src/css/template_preview.css',
            'dev_whatsapp_integration/static/src/css/dashboard.css',
            'dev_whatsapp_integration/static/src/css/discuss_wa.css',
            'dev_whatsapp_integration/static/src/js/chatter/wa_chatter_button.js',
            'dev_whatsapp_integration/static/src/xml/chatter/wa_chatter_button.xml',
        ],
    },
    'demo': [],
    'test': [],
    'css': [],
    'qweb': [],
    'js': [],
    'images': ['images/main_screenshot.png'],
    'installable': True,
    'application': True,
    'auto_install': False,
    
    #author and support Details
    'author': 'DevIntelle Consulting Service Pvt.Ltd',
    'website': 'https://www.devintellecs.com',    
    'maintainer': 'DevIntelle Consulting Service Pvt.Ltd', 
    'support': 'devintelle@gmail.com',
    'price':99.0,
    'currency':'USD',
    'live_test_url':'https://www.youtube.com/playlist?list=PLFEwomCwV06X0G1EwuSkGWzZLV92fsR0a',
    'license': 'OPL-1',
}
