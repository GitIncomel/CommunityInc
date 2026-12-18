/** @odoo-module */

import { registerThreadAction } from "@mail/core/common/thread_actions";
import { _t } from "@web/core/l10n/translation";

/**
 * Transfer Chat action — appears as an icon button in the WhatsApp
 * Discuss thread header (top-right action area).
 */
registerThreadAction("wa-transfer-chat", {
    condition({ owner, thread }) {
        return (
            thread?.model === "discuss.channel" &&
            (thread?.channel_type === "whatsapp" || thread?.type === "whatsapp") &&
            !owner.isDiscussSidebarChannelActions &&
            (!owner.props.chatWindow || owner.props.chatWindow.isOpen)
        );
    },
    icon: "fa fa-fw fa-exchange",
    name: _t("Transfer Chat"),
    open({ owner, thread }) {
        owner.env.services.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Transfer Chat"),
            res_model: "wa.chat.transfer.wizard",
            views: [[false, "form"]],
            target: "new",
            context: {
                default_channel_id: thread.id,
                default_current_user_id: thread.wa_assigned_user_id || false,
            },
        });
    },
    sequence: 15,
    sequenceGroup: 20,
});
