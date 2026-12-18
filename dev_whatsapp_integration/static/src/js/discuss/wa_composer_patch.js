/** @odoo-module */

import { Composer } from "@mail/core/common/composer";
import { patch } from "@web/core/utils/patch";
import {
  useState,
  onWillStart,
  onWillUpdateProps,
  onWillDestroy,
} from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";

/**
 * Patch the Discuss Composer to add WhatsApp-specific features:
 *
 * 1. Template picker button: When the current thread is a WhatsApp channel,
 *    adds a button to select and send a pre-approved template message.
 *
 * 2. 24-hour window warning: Shows a visual indicator when the 24-hour
 *    customer service window is about to expire or has expired, meaning
 *    only template messages can be sent.
 */
patch(Composer.prototype, {
  setup() {
    super.setup(...arguments);
    this.actionService = useService("action");
    this.notification = useService("notification");

    this.waComposerState = useState({
      showTemplatePicker: false,
      templates: [],
      templateSearchQuery: "",
      windowExpiry: null,
      windowActive: true,
      loadingTemplates: false,
    });

    this._windowRefreshInterval = null;

    onWillStart(() => {
      this._refreshWindowIfNeeded();
    });

    onWillUpdateProps(() => {
      this._refreshWindowIfNeeded();
    });

    onWillDestroy(() => {
      this._clearWindowInterval();
    });
  },

  /**
   * Fetch window status and start periodic refresh if on a WA thread.
   */
  _refreshWindowIfNeeded() {
    this._clearWindowInterval();
    if (this.isWhatsAppThread) {
      this._checkWindowStatus();
      // Refresh every 60 seconds so the countdown stays current
      this._windowRefreshInterval = setInterval(() => {
        this._checkWindowStatus();
      }, 60_000);
    }
  },

  _clearWindowInterval() {
    if (this._windowRefreshInterval) {
      clearInterval(this._windowRefreshInterval);
      this._windowRefreshInterval = null;
    }
  },

  /**
   * Check if the current thread is a WhatsApp channel.
   * @returns {boolean}
   */
  get isWhatsAppThread() {
    const thread = this.props.composer?.thread || this.thread;
    if (!thread) {
      return false;
    }
    return thread.type === "whatsapp" || thread.channel_type === "whatsapp";
  },

  /**
   * Check if the 24-hour messaging window is still active.
   * When the window expires, only template messages can be sent.
   * @returns {boolean}
   */
  get isWindowActive() {
    if (!this.isWhatsAppThread) {
      return true;
    }
    // Check local state first (refreshed via RPC), then thread store data
    if (this.waComposerState.windowExpiry) {
      return this.waComposerState.windowActive;
    }
    const thread = this.props.composer?.thread || this.thread;
    if (thread && thread.wa_window_open !== undefined) {
      return thread.wa_window_open;
    }
    return this.waComposerState.windowActive;
  },

  /**
   * Get human-readable time remaining for the messaging window.
   * @returns {string} Time remaining display string
   */
  get windowTimeRemaining() {
    // Prefer local state, fall back to thread store data
    let expiry = this.waComposerState.windowExpiry;
    if (!expiry) {
      const thread = this.props.composer?.thread || this.thread;
      expiry = thread?.wa_window_expires;
    }
    if (!expiry) {
      return "";
    }
    // Odoo datetime strings lack a TZ indicator → append "Z" for UTC
    const utcStr =
      String(expiry).replace(" ", "T") + (expiry.endsWith("Z") ? "" : "Z");
    const expiryDate = new Date(utcStr);
    const diffMs = expiryDate - new Date();

    if (diffMs <= 0) {
      return "Expired";
    }

    const hours = Math.floor(diffMs / (1000 * 60 * 60));
    const minutes = Math.floor((diffMs % (1000 * 60 * 60)) / (1000 * 60));

    if (hours > 0) {
      return `${hours}h ${minutes}m remaining`;
    }
    return `${minutes}m remaining`;
  },

  /**
   * Toggle the template picker dropdown visibility.
   * Loads templates if not already loaded.
   */
  async toggleTemplatePicker() {
    if (
      !this.waComposerState.showTemplatePicker &&
      !this.waComposerState.templates.length
    ) {
      await this._loadTemplates();
    }
    this.waComposerState.showTemplatePicker =
      !this.waComposerState.showTemplatePicker;
  },

  /**
   * Open the template picker wizard (action-based fallback) or sidebar.
   */
  onClickWaTemplate() {
    const thread = this.props.composer?.thread || this.thread;
    if (!thread) {
      return;
    }

    // Try sidebar approach first
    const container =
      document.querySelector(".o-mail-ChatWindow, .o_mail_discuss_app") ||
      document;
    const panelBtn = container.querySelector('button[name="wa-templates"]');
    if (panelBtn) {
      panelBtn.click();
      return;
    }

    // Action-based fallback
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

  /**
   * Load approved templates from the server.
   */
  async _loadTemplates() {
    this.waComposerState.loadingTemplates = true;
    try {
      const thread = this.props.composer?.thread || this.thread;
      const accountId = thread?.wa_account_id?.[0] || false;

      const templates = await rpc("/web/dataset/call_kw", {
        model: "wa.template",
        method: "search_read",
        args: [
          [
            ["state", "=", "approved"],
            ...(accountId ? [["wa_account_id", "=", accountId]] : []),
          ],
        ],
        kwargs: {
          fields: [
            "id",
            "name",
            "category",
            "language",
            "body",
            "header_type",
            "header_text",
          ],
          limit: 100,
          order: "name asc",
        },
      });
      this.waComposerState.templates = templates || [];
    } catch (error) {
      console.error("Failed to load WhatsApp templates", error);
      this.waComposerState.templates = [];
    }
    this.waComposerState.loadingTemplates = false;
  },

  /**
   * Filter templates based on search query.
   * @returns {Array} Filtered template list
   */
  get filteredTemplates() {
    const query = (
      this.waComposerState.templateSearchQuery || ""
    ).toLowerCase();
    if (!query) {
      return this.waComposerState.templates;
    }
    return this.waComposerState.templates.filter(
      (tpl) =>
        (tpl.name || "").toLowerCase().includes(query) ||
        (tpl.category || "").toLowerCase().includes(query),
    );
  },

  /**
   * Select a template to send.
   * @param {Object} template - The selected template record
   */
  async onSelectTemplate(template) {
    this.waComposerState.showTemplatePicker = false;
    this.waComposerState.templateSearchQuery = "";

    const thread = this.props.composer?.thread || this.thread;
    if (!thread) {
      return;
    }

    try {
      await rpc("/web/dataset/call_kw", {
        model: "discuss.channel",
        method: "wa_send_template",
        args: [[thread.id], template.id],
        kwargs: {},
      });
      this.notification.add(`Template "${template.name}" sent successfully.`, {
        type: "success",
      });
    } catch (error) {
      this.notification.add(
        `Failed to send template: ${error.message || "Unknown error"}`,
        { type: "danger" },
      );
    }
  },

  /**
   * Update template search query for filtering.
   * @param {Event} ev - Input event from the search field
   */
  onTemplateSearch(ev) {
    this.waComposerState.templateSearchQuery = ev.target.value;
  },

  /**
   * Check the 24-hour window status for the current WhatsApp thread.
   */
  async _checkWindowStatus() {
    const thread = this.props.composer?.thread || this.thread;
    if (!thread || !this.isWhatsAppThread) {
      return;
    }
    try {
      const result = await rpc("/web/dataset/call_kw", {
        model: "discuss.channel",
        method: "wa_check_window",
        args: [[thread.id]],
        kwargs: {},
      });
      if (result) {
        this.waComposerState.windowExpiry = result.expiry;
        this.waComposerState.windowActive = result.active;
      }
    } catch (error) {
      // Silently fail - window status is informational
      console.warn("Could not check WhatsApp window status", error);
    }
  },
});
