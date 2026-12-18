import { patch } from "@web/core/utils/patch";
import { ThreadAction } from "@mail/core/common/thread_actions";

/**
 * Extend the ThreadAction condition so that the "create-lead" action
 * registered by crm_livechat also becomes visible on WhatsApp channels.
 * The crm_livechat patch already handles livechat channels.
 */
patch(ThreadAction.prototype, {
  _condition({ action, owner, store, thread }) {
    if (
      action.id === "create-lead" &&
      thread?.channel_type === "whatsapp" &&
      store.has_access_create_lead &&
      !owner.isDiscussSidebarChannelActions
    ) {
      return true;
    }
    return super._condition(...arguments);
  },
});
