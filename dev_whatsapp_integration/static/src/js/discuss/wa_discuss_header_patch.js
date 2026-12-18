/** @odoo-module */

import { DiscussContent } from "@mail/core/public_web/discuss_content";
import { patch } from "@web/core/utils/patch";

/**
 * Patch the DiscussContent component to add a helper that computes the
 * human-readable time remaining for the WhatsApp 24-hour window.
 *
 * Displayed in the thread header, directly below the channel name.
 */
patch(DiscussContent.prototype, {
  /**
   * Return a human-readable string like "23h 55m remaining" for the
   * WhatsApp 24-hour messaging window.
   *
   * Odoo stores datetimes as UTC strings in the format
   * "YYYY-MM-DD HH:MM:SS" (no timezone suffix).  We must append "Z"
   * so the browser's Date parser treats them as UTC.
   *
   * @param {Object} thread — the current Thread record
   * @returns {string}
   */
  getWaWindowRemaining(thread) {
    const expiry = thread?.wa_window_expires;
    if (!expiry) {
      return "Window active";
    }

    let diffMs = 0;
    if (window.luxon) {
      try {
        let luxonExpiry;
        if (typeof expiry === "string") {
          // Odoo strings "2024-03-20 15:30:00" or SQL-style "2024-03-20 15:30:00.000 +00:00"
          luxonExpiry = luxon.DateTime.fromSQL(expiry, { zone: 'utc' });
          if (!luxonExpiry.isValid) {
            // Try ISO fallback
            luxonExpiry = luxon.DateTime.fromISO(expiry.replace(' ', 'T'), { zone: 'utc' });
          }
        } else if (expiry && typeof expiry.toUTC === "function") {
          // Already a luxon object
          luxonExpiry = expiry.toUTC();
        } else {
          luxonExpiry = luxon.DateTime.fromJSDate(new Date(expiry), { zone: 'utc' });
        }

        if (!luxonExpiry || !luxonExpiry.isValid) {
          return "Window active";
        }
        diffMs = luxonExpiry.diff(luxon.DateTime.utc()).as('milliseconds');
      } catch (e) {
        console.error("WhatsApp Window: luxon parsing failed", e);
      }
    }

    // Fallback if luxon failed or is not available
    if (!diffMs) {
      let expiryDate;
      if (typeof expiry === "string") {
        const utcStr = expiry.replace(" ", "T") + (expiry.endsWith("Z") ? "" : "Z");
        expiryDate = new Date(utcStr);
      } else if (expiry && typeof expiry.toJSDate === "function") {
        expiryDate = expiry.toJSDate();
      } else {
        expiryDate = new Date(expiry);
      }
      diffMs = expiryDate - new Date();
    }

    if (diffMs <= 0 || isNaN(diffMs)) {
      return "Window expired";
    }

    const hours = Math.floor(diffMs / (1000 * 60 * 60));
    const minutes = Math.floor((diffMs % (1000 * 60 * 60)) / (1000 * 60));

    if (hours > 0) {
      return `${hours}h ${minutes}m remaining`;
    }
    return `${minutes}m remaining`;
  },
});
