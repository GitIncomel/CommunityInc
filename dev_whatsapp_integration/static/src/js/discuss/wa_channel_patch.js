/** @odoo-module */

import { DiscussSidebar } from "@mail/core/public_web/discuss_sidebar";
import { patch } from "@web/core/utils/patch";
import { useState } from "@odoo/owl";

/**
 * Patch the Discuss sidebar to add a WhatsApp channels category.
 *
 * This patch injects a "WhatsApp" section into the sidebar that lists
 * all channels of type "whatsapp". It uses the existing channel store
 * and filters channels by their channel_type field.
 */
patch(DiscussSidebar.prototype, {
    setup() {
        super.setup(...arguments);
        this.waState = useState({
            isWhatsAppOpen: true,
        });
    },

    /**
     * Get WhatsApp channels from the channel store.
     * Filters discuss.channel records where channel_type === 'whatsapp'.
     * @returns {Array} Sorted list of WhatsApp channel records
     */
    get whatsappChannels() {
        const store = this.store || this.env.services["mail.store"];
        if (!store || !store.Thread) {
            return [];
        }
        const threads = Object.values(store.Thread.records || {});
        return threads
            .filter(
                (thread) =>
                    (thread.type === "whatsapp" ||
                    thread.channel_type === "whatsapp") &&
                    thread.displayInSidebar
            )
            .sort((a, b) => {
                // Sort by most recent message first
                const aDate = a.lastMessage?.date || a.last_interest_dt || "";
                const bDate = b.lastMessage?.date || b.last_interest_dt || "";
                return aDate > bDate ? -1 : aDate < bDate ? 1 : 0;
            });
    },

    /**
     * Toggle the WhatsApp sidebar section open/closed.
     */
    toggleWhatsAppSection() {
        this.waState.isWhatsAppOpen = !this.waState.isWhatsAppOpen;
    },

    /**
     * Total unread-message count across all WhatsApp channels.
     * Used for the badge beside the section title.
     * @returns {number}
     */
    get whatsappUnreadCount() {
        return this.whatsappChannels.reduce(
            (sum, ch) => sum + (ch.message_unread_counter || 0),
            0
        );
    },

    /**
     * Human-readable window expiry for tooltip on the status dot.
     * @param {Object} channel - The thread record
     * @returns {string}
     */
    getWindowExpiry(channel) {
        const expiry = channel.wa_window_expires;
        if (!expiry) {
            return "Window active";
        }
        // Odoo datetime strings lack a TZ indicator → append "Z" for UTC
        const utcStr = String(expiry).replace(" ", "T") + (expiry.endsWith("Z") ? "" : "Z");
        const expiryDate = new Date(utcStr);
        const diffMs = expiryDate - new Date();
        if (diffMs <= 0) {
            return "Window expired";
        }
        const hours = Math.floor(diffMs / (1000 * 60 * 60));
        const minutes = Math.floor((diffMs % (1000 * 60 * 60)) / (1000 * 60));
        if (hours > 0) {
            return `Expires in ${hours}h ${minutes}m`;
        }
        return `Expires in ${minutes}m`;
    },

    /**
     * Open a specific WhatsApp thread in the Discuss view.
     * @param {Object} thread - The thread record to open
     */
    onClickWhatsAppChannel(thread) {
        thread.setAsDiscussThread();
    },
});
