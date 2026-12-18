/** @odoo-module */

import { ActionPanel } from "@mail/discuss/core/common/action_panel";
import { registerThreadAction } from "@mail/core/common/thread_actions";

import {
  Component,
  onWillStart,
  onWillUpdateProps,
  useState,
  markup,
} from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";
import { _t } from "@web/core/l10n/translation";

/**
 * WhatsApp Template Panel — right-side panel in Discuss for WhatsApp channels.
 *
 * Two states:
 *   1. Template list with search
 *   2. Preview + variable inputs + Send button
 */
export class WaTemplatePanel extends Component {
  static template = "dev_whatsapp_integration.WaTemplatePanel";
  static components = { ActionPanel };
  static props = ["thread"];

  setup() {
    super.setup();
    this.notification = useService("notification");

    /** Cached server-side channel record (wa_phone, wa_account_id, wa_partner_id). */
    this._channelData = null;

    this.state = useState({
      templates: [],
      loading: false,
      searchQuery: "",
      selectedTemplate: null,
      variables: [],
      buttons: [],
      variableValues: {},
      sending: false,
    });

    onWillStart(async () => {
      await this._fetchChannelData();
      await this._loadTemplates();
    });
    onWillUpdateProps(async (nextProps) => {
      if (nextProps.thread?.id !== this.props.thread?.id) {
        this.state.selectedTemplate = null;
        this._channelData = null;
        await this._fetchChannelData(nextProps.thread);
        await this._loadTemplates();
      }
    });
  }

  // -------------------------------------------------------------------------
  // Channel Data & Phone Resolution
  // -------------------------------------------------------------------------

  /**
   * Read wa_phone, wa_account_id and wa_partner_id from the server once
   * so we don't depend on the JS mail-store thread object for custom fields.
   */
  async _fetchChannelData(thread) {
    thread = thread || this.props.thread;
    if (!thread?.id) {
      return;
    }
    try {
      const data = await rpc("/web/dataset/call_kw", {
        model: "discuss.channel",
        method: "read",
        args: [[thread.id]],
        kwargs: { fields: ["wa_phone", "wa_account_id", "wa_partner_id"] },
      });
      this._channelData = (data && data[0]) || null;
    } catch (e) {
      console.error("Failed to fetch channel data", e);
      this._channelData = null;
    }
  }

  /**
   * Resolve the recipient phone number:
   *   1. channel.wa_phone
   *   2. channel.wa_partner_id → res.partner.mobile / phone
   */
  async _resolvePhone() {
    // 1. Direct wa_phone on the channel
    if (this._channelData?.wa_phone) {
      return this._channelData.wa_phone;
    }

    // 2. Fall back to partner's mobile / phone
    const partnerId = this._channelData?.wa_partner_id;
    const pid =
      partnerId && (Array.isArray(partnerId) ? partnerId[0] : partnerId);
    if (pid) {
      try {
        const partnerData = await rpc("/web/dataset/call_kw", {
          model: "res.partner",
          method: "read",
          args: [[pid]],
          kwargs: { fields: ["phone"] },
        });
        const partner = partnerData && partnerData[0];
        if (partner) {
          return partner.phone || false;
        }
      } catch (e) {
        console.error("Failed to read partner phone", e);
      }
    }
    return false;
  }

  // -------------------------------------------------------------------------
  // Template Loading
  // -------------------------------------------------------------------------

  async _loadTemplates() {
    this.state.loading = true;
    try {
      const domain = [
        ["state", "=", "approved"],
        ["model_id.model", "=", "res.partner"],
      ];
      // ["model_id", "=", false],
      // Use server-side channel data for account filtering
      const accountId = this._channelData?.wa_account_id;
      if (accountId) {
        const id = Array.isArray(accountId) ? accountId[0] : accountId;
        if (id) {
          domain.push(["account_id", "=", id]);
        }
      }
      this.state.templates =
        (await rpc("/web/dataset/call_kw", {
          model: "wa.template",
          method: "search_read",
          args: [domain],
          kwargs: {
            fields: [
              "name",
              "display_name",
              "category",
              "language",
              "body",
              "header_type",
              "header_text",
              "footer",
              "template_type",
            ],
            limit: 200,
            order: "name asc",
          },
        })) || [];
    } catch (e) {
      console.error("Failed to load WhatsApp templates", e);
      this.state.templates = [];
    }
    this.state.loading = false;
  }

  // -------------------------------------------------------------------------
  // Filtering
  // -------------------------------------------------------------------------

  get filteredTemplates() {
    const query = (this.state.searchQuery || "").toLowerCase();
    if (!query) {
      return this.state.templates;
    }
    return this.state.templates.filter(
      (tpl) =>
        (tpl.name || "").toLowerCase().includes(query) ||
        (tpl.category || "").toLowerCase().includes(query),
    );
  }

  truncate(text, maxLen) {
    if (!text || text.length <= maxLen) {
      return text || "";
    }
    return text.substring(0, maxLen) + "\u2026";
  }

  onSearchInput(ev) {
    this.state.searchQuery = ev.target.value;
  }

  // -------------------------------------------------------------------------
  // Template Selection
  // -------------------------------------------------------------------------

  async selectTemplate(tpl) {
    this.state.selectedTemplate = tpl;
    try {
      const [variables, buttons] = await Promise.all([
        rpc("/web/dataset/call_kw", {
          model: "wa.template.variable",
          method: "search_read",
          args: [[["template_id", "=", tpl.id]]],
          kwargs: {
            fields: ["component", "position", "sample_value", "default_value"],
            order: "component, position",
          },
        }),
        rpc("/web/dataset/call_kw", {
          model: "wa.template.button",
          method: "search_read",
          args: [[["template_id", "=", tpl.id]]],
          kwargs: {
            fields: ["type", "text", "url", "phone_number", "sequence"],
            order: "sequence",
          },
        }),
      ]);
      this.state.variables = variables || [];
      this.state.buttons = buttons || [];

      const thread = this.props.thread;
      // Fetch resolved values from backend for this channel
      let resolvedVals = {};
      if (thread && thread.model === "discuss.channel") {
        resolvedVals = await rpc("/web/dataset/call_kw", {
          model: "wa.template",
          method: "resolve_variables",
          args: [[tpl.id], "discuss.channel", thread.id],
          kwargs: {},
        });
      }

      // Seed variable inputs with resolved / defaults / samples
      const vals = {};
      for (const v of this.state.variables) {
        const key = v.component + "_" + v.position;
        vals[key] =
          resolvedVals[key] || v.default_value || v.sample_value || "";
      }
      this.state.variableValues = vals;
    } catch (e) {
      console.error("Failed to load template details", e);
      this.state.variables = [];
      this.state.buttons = [];
    }
  }

  onBack() {
    this.state.selectedTemplate = null;
    this.state.variables = [];
    this.state.buttons = [];
    this.state.variableValues = {};
  }

  onVariableInput(key, ev) {
    this.state.variableValues[key] = ev.target.value;
  }

  // -------------------------------------------------------------------------
  // Preview Helpers
  // -------------------------------------------------------------------------

  get previewHeader() {
    const tpl = this.state.selectedTemplate;
    if (!tpl || tpl.header_type !== "text") {
      return "";
    }
    let text = tpl.header_text || "";
    for (const v of this.state.variables.filter(
      (v) => v.component === "header",
    )) {
      const key = "header_" + v.position;
      const val = this.state.variableValues[key] || "{{" + v.position + "}}";
      text = text.replace("{{" + v.position + "}}", val);
    }
    return text;
  }

  get previewBody() {
    const tpl = this.state.selectedTemplate;
    if (!tpl) {
      return "";
    }
    let text = tpl.body || "";
    for (const v of this.state.variables.filter(
      (v) => v.component === "body",
    )) {
      const key = "body_" + v.position;
      const val = this.state.variableValues[key] || "{{" + v.position + "}}";
      text = text.replace("{{" + v.position + "}}", val);
    }
    return this._renderBody(text);
  }

  get hasMediaHeader() {
    const tpl = this.state.selectedTemplate;
    return (
      tpl &&
      tpl.header_type &&
      tpl.header_type !== "none" &&
      tpl.header_type !== "text"
    );
  }

  get mediaHeaderIcon() {
    const map = {
      image: "fa-image",
      video: "fa-video-camera",
      document: "fa-file",
      location: "fa-map-marker",
    };
    return map[this.state.selectedTemplate?.header_type] || "";
  }

  /**
   * Convert WhatsApp markdown formatting to HTML.
   * Escapes HTML first to prevent XSS, then applies WA formatting.
   */
  _renderBody(text) {
    if (!text) {
      return "";
    }
    // Convert existing <br/> to newlines first so they don't get escaped
    text = text.replace(/<br\s*\/?>/gi, "\n");
    // Escape HTML
    text = text
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    // WhatsApp formatting
    text = text.replace(/\*([^*]+)\*/g, "<b>$1</b>");
    text = text.replace(/_([^_]+)_/g, "<i>$1</i>");
    text = text.replace(/~([^~]+)~/g, "<s>$1</s>");
    text = text.replace(/```([^`]+)```/g, "<code>$1</code>");
    text = text.replace(/\n/g, "<br/>");
    return markup(text);
  }

  getButtonIcon(type) {
    const map = {
      quick_reply: "fa-reply",
      url: "fa-external-link",
      phone_number: "fa-phone",
      copy_code: "fa-copy",
      flow: "fa-share-alt",
    };
    return map[type] || "fa-circle-o";
  }

  // -------------------------------------------------------------------------
  // Send
  // -------------------------------------------------------------------------

  async onSend() {
    const tpl = this.state.selectedTemplate;
    const thread = this.props.thread;
    if (!tpl || !thread) {
      return;
    }

    // Resolve phone from channel record → partner record
    const phone = await this._resolvePhone();
    if (!phone) {
      this.notification.add(
        _t("No WhatsApp phone number found for this channel or its contact."),
        { type: "danger" },
      );
      return;
    }

    // Build variable_values dict: { body: {1: "val"}, header: {1: "val"} }
    const variableValues = {};
    for (const v of this.state.variables) {
      const key = v.component + "_" + v.position;
      const val = this.state.variableValues[key] || "";
      if (!variableValues[v.component]) {
        variableValues[v.component] = {};
      }
      variableValues[v.component][v.position] = val;
    }

    this.state.sending = true;
    try {
      await rpc("/web/dataset/call_kw", {
        model: "wa.template",
        method: "send_to_phone",
        args: [[tpl.id], phone],
        kwargs: {
          variable_values: variableValues,
          res_model: "discuss.channel",
          res_id: thread.id,
        },
      });

      // Post notification in channel
      await rpc("/web/dataset/call_kw", {
        model: "discuss.channel",
        method: "message_post",
        args: [[thread.id]],
        kwargs: {
          body: `Template "${tpl.display_name || tpl.name}" sent`,
          message_type: "notification",
          subtype_xmlid: "mail.mt_comment",
        },
      });

      // Reactivate window in backend and locally
      await rpc("/web/dataset/call_kw", {
        model: "discuss.channel",
        method: "wa_reactivate_window",
        args: [[thread.id]],
        kwargs: {},
      });
      if (thread) {
        thread.wa_window_open = true;
        if (window.luxon) {
          thread.wa_window_expires = luxon.DateTime.utc()
            .plus({ hours: 24 })
            .toFormat("yyyy-MM-dd HH:mm:ss");
        } else {
          const d = new Date();
          d.setHours(d.getHours() + 24);
          thread.wa_window_expires = d
            .toISOString()
            .replace("T", " ")
            .substring(0, 19);
        }
      }

      this.notification.add(`Template "${tpl.name}" sent successfully.`, {
        type: "success",
      });
      this.onBack();
    } catch (error) {
      this.notification.add(
        `Failed to send template: ${error.message || "Unknown error"}`,
        { type: "danger" },
      );
    }
    this.state.sending = false;
  }
}

// -----------------------------------------------------------------------------
// Registry: show template icon only for WhatsApp channels
// Uses Odoo 19 API: actionPanelComponent renders as a right-side panel.
// -----------------------------------------------------------------------------
registerThreadAction("wa-templates", {
  actionPanelComponent: WaTemplatePanel,
  condition({ owner, thread }) {
    return (
      thread?.channel_type === "whatsapp" &&
      !owner.isDiscussSidebarChannelActions &&
      (!owner.props.chatWindow || owner.props.chatWindow.isOpen)
    );
  },
  panelOuterClass: "o-mail-discussSidebarBgColor bg-inherit",
  icon: "fa fa-fw fa-file-text-o",
  name: _t("Templates"),
  sequence: 5,
  sequenceGroup: 10,
  toggle: true,
});
