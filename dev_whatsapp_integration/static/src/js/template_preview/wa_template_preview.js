/** @odoo-module */

import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { markup } from "@odoo/owl";

export class WaTemplatePreview extends Component {
  static template = "dev_whatsapp_integration.WaTemplatePreview";
  static props = { ...standardWidgetProps };

  setup() {
    this.orm = useService("orm");
    this._lastAccountId = null;
    this.state = useState({
      templateType: "standard",
      headerType: "none",
      headerText: "",
      headerAttachmentName: "",
      body: "",
      renderedBody: "",
      footer: "",
      buttons: [],
      templateState: "draft",
      // Authentication
      authOtpType: "",
      authCodeExpiry: 10,
      authSecurityText: false,
      // LTO
      ltoText: "",
      ltoHasExpiration: false,
      // Location
      locationName: "",
      locationAddress: "",
      // Carousel
      carouselCards: [],
      // Computed
      hasContent: false,
      // Account Details
      accountId: false,
      accountName: "Preview",
      accountHasImage: false,
    });

    useRecordObserver((record) => {
      this._updateFromRecord(record);
    });
  }

  _updateFromRecord(record) {
    if (!record || !record.data) return;
    const data = record.data;

    const templateType = data.template_type || "standard";
    const headerType = data.header_type || "none";
    let headerText = data.header_text || "";
    const body = data.body || "";
    const footer = data.footer || "";
    const templateState = data.state || "draft";

    // Account
    let accountId = false;
    if (data.account_id) {
      if (Array.isArray(data.account_id)) {
        accountId = data.account_id[0];
      } else if (
        data.account_id.records &&
        data.account_id.records.length > 0
      ) {
        accountId = data.account_id.records[0].data.id;
      } else if (data.account_id[0]) {
        accountId = data.account_id[0];
      }
    }

    if (accountId && accountId !== this._lastAccountId) {
      this._lastAccountId = accountId;
      this.orm
        .read(
          "wa.account",
          [accountId],
          ["business_name", "image_1920", "name"],
        )
        .then((result) => {
          if (result && result.length) {
            this.state.accountName =
              result[0].business_name || result[0].name || "Preview";
            this.state.accountHasImage = !!result[0].image_1920;
          }
        })
        .catch((e) => {
          console.warn("Could not fetch wa.account details: ", e);
        });
    } else if (!accountId) {
      this.state.accountName = "Preview";
      this.state.accountHasImage = false;
      this._lastAccountId = null;
    }

    // Header attachment
    let headerAttachmentName = "";
    if (
      data.header_attachment_ids &&
      data.header_attachment_ids.records &&
      data.header_attachment_ids.records.length > 0
    ) {
      const firstAtt = data.header_attachment_ids.records[0].data;
      headerAttachmentName =
        firstAtt.name || firstAtt.display_name || "Attachment";
    } else if (
      Array.isArray(data.header_attachment_ids) &&
      data.header_attachment_ids.length
    ) {
      headerAttachmentName = "Attachment";
    }

    // Collect values from variable_ids
    // Supports both template form (sample_value) and wizard (value) fields
    const sampleValues = {};
    if (data.variable_ids && data.variable_ids.records) {
      for (const varRec of data.variable_ids.records) {
        const vd = varRec.data;
        const comp = vd.component || "body";
        const pos = vd.position || 1;
        const val = vd.value || vd.sample_value || vd.default_value || "";
        if (val) sampleValues[`${comp}_${pos}`] = val;
      }
    }

    // Substitute placeholders
    headerText = this._substitutePlaceholders(
      headerText,
      sampleValues,
      "header",
    );
    const substitutedBody = this._substitutePlaceholders(
      body,
      sampleValues,
      "body",
    );
    const renderedBody = this._renderWhatsAppFormatting(substitutedBody);

    // Buttons
    let buttons = [];
    if (data.button_ids && data.button_ids.records) {
      buttons = data.button_ids.records.map((btn, i) => ({
        index: i,
        type: btn.data.type || "quick_reply",
        text: btn.data.text || "",
        url: btn.data.url || "",
        phone: btn.data.phone_number || "",
      }));
    }

    // Carousel cards
    let carouselCards = [];
    if (data.carousel_card_ids && data.carousel_card_ids.records) {
      carouselCards = data.carousel_card_ids.records.map((card, i) => {
        const cd = card.data;
        let cardButtons = [];
        if (cd.button_ids && cd.button_ids.records) {
          cardButtons = cd.button_ids.records.map((btn, j) => ({
            index: j,
            type: btn.data.type || "quick_reply",
            text: btn.data.text || "",
            url: btn.data.url || "",
            phone: btn.data.phone_number || "",
          }));
        }

        // Card variables
        const cardSamples = {};
        if (cd.variable_ids && cd.variable_ids.records) {
          for (const vRec of cd.variable_ids.records) {
            const vd = vRec.data;
            const pos = vd.position || 1;
            const val = vd.sample_value || vd.default_value || "";
            if (val) cardSamples[`body_${pos}`] = val;
          }
        }

        const substitutedCardBody = this._substitutePlaceholders(
          cd.body || "",
          cardSamples,
          "body",
        );

        return {
          index: i,
          body: substitutedCardBody,
          renderedBody: markup(
            this._renderWhatsAppFormatting(substitutedCardBody),
          ),
          hasAttachment: !!(
            cd.header_attachment_ids &&
            (cd.header_attachment_ids.records ||
              cd.header_attachment_ids.length)
          ),
          buttons: cardButtons,
        };
      });
    }

    const hasContent = !!(
      body ||
      headerText ||
      headerType !== "none" ||
      buttons.length ||
      templateType !== "standard"
    );

    Object.assign(this.state, {
      templateType,
      headerType,
      headerText,
      headerAttachmentName,
      body: substitutedBody,
      renderedBody: markup(renderedBody),
      footer,
      buttons,
      templateState,
      authOtpType: data.auth_otp_type || "",
      authCodeExpiry: data.auth_code_expiry_minutes || 10,
      authSecurityText: data.auth_add_security_text || false,
      ltoText: data.lto_text || "",
      ltoHasExpiration: data.lto_has_expiration || false,
      locationName: data.location_name || "",
      locationAddress: data.location_address || "",
      carouselCards,
      hasContent,
      accountId,
    });
  }

  _substitutePlaceholders(text, sampleValues, section) {
    if (!text) return text;
    return text.replace(/\{\{(\d+)\}\}/g, (match, index) => {
      const key = `${section}_${index}`;
      return sampleValues[key] || `[Variable ${index}]`;
    });
  }

  _renderWhatsAppFormatting(text) {
    if (!text) return "";
    // Convert existing <br/> to newlines first so they don't get escaped
    let cleanText = text.replace(/<br\s*\/?>/gi, "\n");
    
    let html = cleanText
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    html = html.replace(/```([\s\S]*?)```/g, "<code>$1</code>");
    html = html.replace(/\*(.*?)\*/g, "<strong>$1</strong>");
    html = html.replace(/_(.*?)_/g, "<em>$1</em>");
    html = html.replace(/~(.*?)~/g, "<del>$1</del>");
    html = html.replace(/\n/g, "<br/>");
    return html;
  }


  get currentTime() {
    const now = new Date();
    return now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  getButtonIcon(type) {
    console.log(type);
    const icons = {
      url: "fa-external-link",
      phone_number: "fa-phone",
      quick_reply: "fa-reply",
      copy_code: "fa-copy",
      flow: "fa-share-alt",
    };
    console.log(icons[type]);
    return icons[type] || "fa-reply";
  }

  get mediaTypeLabel() {
    return (
      {
        image: "Image",
        video: "Video",
        document: "Document",
        location: "Location",
      }[this.state.headerType] || ""
    );
  }

  get mediaIconClass() {
    return (
      {
        image: "fa-image",
        video: "fa-play-circle",
        document: "fa-file-o",
        location: "fa-map-marker",
      }[this.state.headerType] || "fa-file-o"
    );
  }

  get isMediaHeader() {
    return ["image", "video", "document", "location"].includes(
      this.state.headerType,
    );
  }

  get isStandard() {
    return this.state.templateType === "standard" || !this.state.templateType;
  }

  get isAuthentication() {
    return this.state.templateType === "authentication";
  }

  get isCarousel() {
    return this.state.templateType === "carousel";
  }

  get isLTO() {
    return this.state.templateType === "limited_time_offer";
  }
}

registry.category("view_widgets").add("wa_template_preview", {
  component: WaTemplatePreview,
});
