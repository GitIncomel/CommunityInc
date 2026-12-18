/** @odoo-module */

import { Thread } from "@mail/core/common/thread";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";

/**
 * Patch the Thread component to show WhatsApp-specific info banners.
 */
patch(Thread.prototype, {
  setup() {
    super.setup(...arguments);
    this.actionService = useService("action");
  },

  /**
   * Check if the current thread is a WhatsApp channel.
   */
  get isWhatsAppThread() {
    const thread = this.props.thread;
    if (!thread) {
      return false;
    }
    return thread.type === "whatsapp" || thread.channel_type === "whatsapp";
  },

  /**
   * Check if the 24-hour messaging window is still active.
   */
  get isWindowActive() {
    if (!this.isWhatsAppThread) {
      return true;
    }
    const thread = this.props.thread;
    if (thread && thread.wa_window_open !== undefined) {
      return thread.wa_window_open;
    }
    return true;
  },

  /**
   * Open the template picker wizard or the side panel.
   */
  onClickWaTemplate() {
    const thread = this.props.thread;
    if (!thread) {
      return;
    }
    const container =
      this.root?.el?.closest(".o-mail-ChatWindow, .o_mail_discuss_app") ||
      document;
    // Attempt to open the sidebar template panel if present
    const panelBtn = container.querySelector('button[name="wa-templates"]');
    if (panelBtn) {
      panelBtn.click();
      return;
    }
    // Fallback: open wizard
    this.actionService.doAction({
      type: "ir.actions.act_window",
      res_model: "wa.compose.wizard",
      views: [[false, "form"]],
      target: "new",
      context: {
        default_channel_id: thread.id,
      },
    });
  },
});
