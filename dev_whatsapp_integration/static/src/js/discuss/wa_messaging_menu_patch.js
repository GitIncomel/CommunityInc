/** @odoo-module */

import { MessagingMenu } from "@mail/core/public_web/messaging_menu";
import { Store } from "@mail/core/common/store_service";
import { Thread } from "@mail/core/common/thread_model";
import { fields } from "@mail/core/common/record";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";

/**
 * Three patches:
 *   1. Thread  — include "whatsapp" in displayToSelf (appear in notifications)
 *                and isChatChannel (show message preview + use unread counter).
 *   2. MessagingMenu — add a "WhatsApp" tab.
 *   3. Store   — map the "whatsapp" tab to its channel_type.
 */

// ---------------------------------------------------------------------------
// 1. Thread — make WhatsApp channels behave like chat channels so they:
//    a) pass the displayToSelf gate  (appear in menuThreads / notifications)
//    b) use newestPersistentMessage   (show message preview, not needaction)
//    c) use unread counter            (instead of needaction counter)
// ---------------------------------------------------------------------------
patch(Thread.prototype, {
  setup() {
    super.setup(...arguments);
    // Override displayToSelf to also accept channel_type "whatsapp"
    this.displayToSelf = fields.Attr(false, {
      compute() {
        return (
          this.self_member_id?.is_pinned ||
          (["channel", "group", "whatsapp"].includes(this.channel_type) &&
            this.hasSelfAsMember)
        );
      },
      onUpdate() {
        this.onPinStateUpdated();
      },
    });
  },
  get isChatChannel() {
    return super.isChatChannel || this.channel_type === "whatsapp";
  },
});

// ---------------------------------------------------------------------------
// 2. MessagingMenu — add the tab entry
// ---------------------------------------------------------------------------
patch(MessagingMenu.prototype, {
  get tabs() {
    return [
      ...super.tabs,
      {
        icon: "fa fa-whatsapp",
        id: "whatsapp",
        label: _t("WhatsApp"),
      },
    ];
  },
});

// ---------------------------------------------------------------------------
// 3. Store — map the "whatsapp" tab to its channel_type
// ---------------------------------------------------------------------------
patch(Store.prototype, {
  tabToThreadType(tab) {
    if (tab === "whatsapp") {
      return ["whatsapp"];
    }
    return super.tabToThreadType(tab);
  },
});
