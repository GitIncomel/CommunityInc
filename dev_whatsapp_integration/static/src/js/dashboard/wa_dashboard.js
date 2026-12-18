/** @odoo-module */

import {
  Component,
  useState,
  onMounted,
  onPatched,
  onWillUnmount,
  useRef,
} from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";
import { loadJS } from "@web/core/assets";
import { user } from "@web/core/user";
import { useEffect } from "@odoo/owl";


export class WaDashboard extends Component {
  static template = "dev_whatsapp_integration.WaDashboard";
  static props = ["*"];

  setup() {
    this.actionService = useService("action");
    this.notification = useService("notification");

    this.volumeChartRef = useRef("volumeChart");

    this._charts = {};
    this._chartsReady = false;
    this._needsChartRender = false;

    const today = new Date().toISOString().split("T")[0];
    this.state = useState({
      loading: true,
      activeTab: "overview",
      dateFrom: today,
      dateTo: today,
      accountId: false,
      accounts: [],
      tiles: {
        total_sent: 0,
        total_delivered: 0,
        total_read: 0,
        total_failed: 0,
        delivery_rate: 0,
        read_rate: 0,
        active_campaigns: 0,
      },
      volumeData: { labels: [], datasets: {} },
      conversations: { total: 0, active: 0, new_period: 0, avg_messages: 0 },
      messageBreakdown: {
        outbound: 0,
        inbound: 0,
        template: 0,
        freeform: 0,
        outbound_pct: 0,
        inbound_pct: 0,
        template_pct: 0,
        freeform_pct: 0,
      },
      recentFailures: [],
      campaignSummary: {
        total_campaigns: 0,
        total_recipients: 0,
        avg_delivery_rate: 0,
        avg_read_rate: 0,
      },
      campaigns: [],
      templateSummary: {
        total: 0,
        approved: 0,
        pending_rejected: 0,
        total_usage: 0,
        quality_distribution: { high: 0, medium: 0, low: 0, unknown: 0 },
      },
      templates: [],
      categoryPerformance: [],
    });

    onMounted(async () => {
      await loadJS("/web/static/lib/Chart/Chart.js");
      this._chartsReady = true;
      await this._fetchData();
    });

    onPatched(() => {
      if (this._needsChartRender && this._chartsReady) {
        this._needsChartRender = false;
        this._renderCharts();
      }
    });

    // Handle company switch from header
    useEffect(
      () => {
        this._fetchData();
      },
      () => [user.activeCompanies]
    );

    onWillUnmount(() => {
      Object.values(this._charts).forEach((c) => c && c.destroy());
      this._charts = {};
    });
  }

  async _fetchData() {
    this.state.loading = true;
    try {
      const r = await rpc("/whatsapp/dashboard/data", {
        date_from: this.state.dateFrom,
        date_to: this.state.dateTo,
        account_id: this.state.accountId || false,
        allowed_company_ids: user.activeCompanies.map((c) => c.id),
      });
      if (r) {
        Object.assign(this.state, {
          accounts: r.accounts || [],
          tiles: r.tiles || this.state.tiles,
          volumeData: r.volume_data || this.state.volumeData,
          conversations: r.conversations || this.state.conversations,
          messageBreakdown: r.message_breakdown || this.state.messageBreakdown,
          recentFailures: r.recent_failures || [],
          campaignSummary: r.campaign_summary || this.state.campaignSummary,
          campaigns: r.campaigns || [],
          templateSummary: r.template_summary || this.state.templateSummary,
          templates: r.templates || [],
          categoryPerformance: r.category_performance || [],
        });
      }
    } catch (e) {
      this.notification.add("Failed to load dashboard data.", {
        type: "danger",
      });
    }
    this._needsChartRender = true;
    this.state.loading = false;
  }

  switchTab(tab) {
    if (this.state.activeTab !== tab) {
      this.state.activeTab = tab;
      this._needsChartRender = true;
    }
  }

  onApplyFilter() {
    this._fetchData();
  }
  onAccountChange(ev) {
    this.state.accountId = ev.target.value ? parseInt(ev.target.value) : false;
    this._fetchData();
  }

  onTileClick(model, domain) {
    const fullDomain = [...domain];
    if (this.state.dateFrom) {
      fullDomain.push(["create_date", ">=", this.state.dateFrom + " 00:00:00"]);
    }
    if (this.state.dateTo) {
      fullDomain.push(["create_date", "<=", this.state.dateTo + " 23:59:59"]);
    }
    if (this.state.accountId) {
      // Different models use different account field names
      const field =
        model === "wa.message" || model === "wa.campaign"
          ? "account_id"
          : "wa_account_id";
      fullDomain.push([field, "=", this.state.accountId]);
    }
    // Add company filter
    if (user.activeCompanies.length) {
      fullDomain.push([
        "company_id",
        "in",
        user.activeCompanies.map((c) => c.id),
      ]);
    }
    this.actionService.doAction({
      type: "ir.actions.act_window",
      res_model: model,
      view_mode: "list,form",
      views: [
        [false, "list"],
        [false, "form"],
      ],
      domain: fullDomain,
    });
  }

  openRecord(model, id) {
    this.actionService.doAction({
      type: "ir.actions.act_window",
      res_model: model,
      res_id: id,
      views: [[false, "form"]],
      target: "current",
    });
  }

  fmt(v) {
    return parseInt(v || 0).toLocaleString();
  }
  pct(v) {
    return parseFloat(v || 0).toFixed(1) + "%";
  }

  // ── Chart helpers ────────────────────────────────────────
  _kill(key) {
    if (this._charts[key]) {
      this._charts[key].destroy();
      delete this._charts[key];
    }
  }

  _renderCharts() {
    const t = this.state.activeTab;
    if (t === "overview") this._drawOverview();
    else if (t === "campaigns") this._drawCampaigns();
    else if (t === "templates") this._drawTemplates();
  }

  // Shared chart defaults — clean, modern, minimal
  _base(extra = {}) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          position: "bottom",
          labels: {
            color: "#5B6670",
            usePointStyle: true,
            pointStyle: "circle",
            padding: 16,
            font: {
              size: 12,
              family: "-apple-system, BlinkMacSystemFont, sans-serif",
            },
          },
        },
        ...extra.plugins,
      },
      scales: extra.scales,
    };
  }

  _barScale() {
    return {
      x: {
        grid: { display: false },
        ticks: { color: "#8696A0", font: { size: 10 } },
      },
      y: {
        beginAtZero: true,
        grid: { color: "#F0F2F5", drawBorder: false },
        ticks: { color: "#8696A0", font: { size: 10 } },
      },
    };
  }

  // ── Overview ─────────────────────────────────────────────
  _drawOverview() {
    // Volume — smooth stacked area chart
    this._kill("volume");
    const vEl = this.volumeChartRef.el;
    if (vEl && this.state.volumeData.labels.length) {
      const ctx = vEl.getContext("2d");
      const ds = this.state.volumeData.datasets;

      // Gradient fills
      const mkGrad = (color, alpha) => {
        const g = ctx.createLinearGradient(0, 0, 0, 280);
        g.addColorStop(
          0,
          color.replace(")", `,${alpha})`).replace("rgb", "rgba"),
        );
        g.addColorStop(1, color.replace(")", ",0.01)").replace("rgb", "rgba"));
        return g;
      };
      const gradSent = mkGrad("rgb(7,94,84)", 0.18);
      const gradDelivered = mkGrad("rgb(37,211,102)", 0.15);
      const gradRead = mkGrad("rgb(52,183,241)", 0.12);

      this._charts.volume = new Chart(ctx, {
        type: "line",
        data: {
          labels: this.state.volumeData.labels,
          datasets: [
            {
              label: "Sent",
              data: ds.sent || [],
              borderColor: "#075E54",
              backgroundColor: gradSent,
              fill: true,
              tension: 0.4,
              pointRadius: 0,
              pointHoverRadius: 5,
              pointHoverBackgroundColor: "#075E54",
              borderWidth: 2.5,
            },
            {
              label: "Delivered",
              data: ds.delivered || [],
              borderColor: "#25D366",
              backgroundColor: gradDelivered,
              fill: true,
              tension: 0.4,
              pointRadius: 0,
              pointHoverRadius: 5,
              pointHoverBackgroundColor: "#25D366",
              borderWidth: 2,
            },
            {
              label: "Read",
              data: ds.read || [],
              borderColor: "#34B7F1",
              backgroundColor: gradRead,
              fill: true,
              tension: 0.4,
              pointRadius: 0,
              pointHoverRadius: 5,
              pointHoverBackgroundColor: "#34B7F1",
              borderWidth: 2,
            },
          ],
        },
        options: this._base({
          scales: {
            x: {
              grid: { display: false },
              ticks: {
                color: "#8696A0",
                font: { size: 10 },
                maxRotation: 0,
                maxTicksLimit: 10,
              },
            },
            y: {
              beginAtZero: true,
              grid: { color: "rgba(0,0,0,0.03)", drawBorder: false },
              ticks: { color: "#8696A0", font: { size: 10 } },
            },
          },
          plugins: {
            legend: {
              position: "bottom",
              labels: {
                color: "#5B6670",
                usePointStyle: true,
                pointStyle: "circle",
                padding: 16,
                font: { size: 12 },
              },
            },
            tooltip: { mode: "index", intersect: false },
          },
          interaction: { mode: "index", intersect: false },
        }),
      });
    }
    // Delivery health rings are pure SVG in the template — no chart needed
  }

  // ── Campaigns — pure HTML, no chart ─────────────────────
  _drawCampaigns() {
    // Campaign comparison is rendered as HTML cards in the template — no chart needed
  }

  // ── Templates — pure HTML, no chart ─────────────────────
  _drawTemplates() {
    // Category performance rendered as HTML cards — no chart needed
  }
}

registry.category("actions").add("wa_dashboard", WaDashboard);
