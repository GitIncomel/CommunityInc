/** @odoo-module **/

import { Chatter } from "@mail/chatter/web_portal/chatter";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";

patch(Chatter.prototype, {
    setup() {
        super.setup(...arguments);
        this.actionService = useService("action");
    },

    async onClickWhatsApp() {
        const thread = this.state.thread;
        if (!thread || !thread.id) {
            // Record not saved yet — save first
            const saved = await this.props.saveRecord?.();
            if (!saved) {
                return;
            }
        }
        this.actionService.doAction({
            type: "ir.actions.act_window",
            name: "Send WhatsApp",
            res_model: "wa.chatter.wizard",
            view_mode: "form",
            views: [[false, "form"]],
            target: "new",
            context: {
                default_res_model: this.props.threadModel,
                default_res_id: this.props.threadId,
            },
        });
    },
});
