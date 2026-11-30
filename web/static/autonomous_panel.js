/**
 * ScholarFlow Literature Watch - Autonomous Research panel.
 *
 * Opt-in controls for the A3 autonomous endpoints. Discovery is never started
 * on page load; the panel only reads status and mutates state on explicit user
 * action. All requests go through the shared authenticated API client.
 */
(function () {
  "use strict";

  const api = window.ScholarFlowAPI;
  const state = { settings: null, pending: false, loading: false };

  const FREQUENCY_LABELS = {
    900: "15 minutes",
    1800: "30 minutes",
    3600: "1 hour",
    10800: "3 hours",
    21600: "6 hours",
    43200: "12 hours",
    86400: "24 hours",
  };
  const ALLOWED_FREQUENCIES = Object.keys(FREQUENCY_LABELS).map(Number);
  const STATUS_DOTS = {
    OFF: "bg-outline",
    SCHEDULED: "bg-secondary",
    RUNNING: "bg-secondary animate-pulse",
    PAUSED: "bg-tertiary",
    STOPPED: "bg-error",
    ERROR: "bg-error",
  };
  const EMERGENCY_MESSAGE =
    "Emergency stop is active. Autonomous execution cannot resume until the stop is cleared by the authorized mechanism.";

  const byId = (id) => document.getElementById(id);
  const setText = (id, value) => {
    const node = byId(id);
    if (!node) return;
    node.textContent = value == null ? "" : String(value);
    node.setAttribute("data-ready", "true");
  };
  const setReady = (id) => {
    const node = byId(id);
    if (node) node.setAttribute("data-ready", "true");
  };
  const errorText = (error) => (error && error.message ? error.message : "Request failed.");

  function frequencyLabel(seconds) {
    const value = Number(seconds);
    return FREQUENCY_LABELS[value] || (Number.isFinite(value) ? `${value} seconds` : "Not set");
  }

  function relativeTime(value) {
    if (!value) return "Never";
    const timestamp = Date.parse(value);
    if (!Number.isFinite(timestamp)) return "N/A";
    const diff = Date.now() - timestamp;
    if (diff < 60000) return "Just now";
    if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`;
    if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`;
    return `${Math.floor(diff / 86400000)}d ago`;
  }

  function outcomeText(raw) {
    if (!raw) return "No outcome recorded.";
    try {
      const data = JSON.parse(raw);
      if (data && typeof data === "object") {
        return data.detail || data.outcome || raw;
      }
      return String(raw);
    } catch {
      return String(raw);
    }
  }

  function setControl(id, disabled, title) {
    const control = byId(id);
    if (!control) return;
    control.disabled = disabled;
    control.title = title || "";
    control.setAttribute("aria-disabled", disabled ? "true" : "false");
  }

  function updateControls(status, settings) {
    const stopped = status === "STOPPED" || (settings && settings.is_stopped === true);
    const enabled = !!(settings && settings.enabled);
    const paused = status === "PAUSED";

    setControl("autonomous-save-btn", false, "");
    setControl(
      "autonomous-enable-btn",
      enabled || stopped,
      stopped ? "Autonomous agent is emergency-stopped." : ""
    );
    setControl(
      "autonomous-pause-btn",
      !enabled || paused || stopped,
      stopped ? "Autonomous agent is emergency-stopped." : ""
    );
    setControl(
      "autonomous-resume-btn",
      !enabled || !paused || stopped,
      stopped ? "Clear the emergency stop before resuming." : ""
    );
    setControl("autonomous-disable-btn", !enabled && status === "OFF", "");
  }

  function render(settings) {
    if (!settings || typeof settings !== "object") {
      throw new Error("Invalid autonomous settings response.");
    }
    state.settings = settings;
    const stopped = settings.is_stopped === true;
    const status = stopped ? "STOPPED" : String(settings.status || "OFF").toUpperCase();

    setText("autonomous-status", `Status: ${status}`);
    const dot = byId("autonomous-status-dot");
    if (dot) dot.className = `w-2 h-2 rounded-full ${STATUS_DOTS[status] || "bg-outline"}`;
    setReady("autonomous-status-badge");

    setText("autonomous-enabled", settings.enabled ? "Yes" : "No");
    setText("autonomous-frequency", frequencyLabel(settings.frequency_seconds));
    setText("autonomous-last-run", relativeTime(settings.last_run_at));
    setText("autonomous-next-run", settings.next_run_at ? relativeTime(settings.next_run_at) : "Not scheduled");
    setText(
      "autonomous-outcome",
      stopped ? EMERGENCY_MESSAGE : outcomeText(settings.last_outcome)
    );

    const topic = byId("autonomous-topic");
    if (topic && document.activeElement !== topic) {
      topic.value = settings.topic == null ? "" : String(settings.topic);
    }
    const select = byId("autonomous-frequency-select");
    if (select && FREQUENCY_LABELS[Number(settings.frequency_seconds)]) {
      select.value = String(settings.frequency_seconds);
    }

    updateControls(status, settings);
  }

  function setFeedback(message, kind) {
    const node = byId("autonomous-feedback");
    if (!node) return;
    node.textContent = message || "";
    node.className = kind === "error"
      ? "font-body-sm text-body-sm text-error"
      : "font-body-sm text-body-sm text-secondary";
    node.setAttribute("data-ready", "true");
  }

  function setBusy(busy) {
    ["autonomous-save-btn", "autonomous-enable-btn", "autonomous-pause-btn", "autonomous-resume-btn", "autonomous-disable-btn"].forEach((id) => {
      const control = byId(id);
      if (!control) return;
      if (busy) {
        control.disabled = true;
        control.setAttribute("aria-busy", "true");
      } else {
        control.setAttribute("aria-busy", "false");
      }
    });
  }

  async function runAction(action, successMessage) {
    if (state.pending) return;
    state.pending = true;
    setBusy(true);
    setFeedback("", "");
    try {
      const result = await action();
      render(result);
      setFeedback(successMessage, "success");
    } catch (error) {
      setFeedback(errorText(error), "error");
    } finally {
      state.pending = false;
      setBusy(false);
      if (state.settings) updateControls(String(state.settings.status || "OFF").toUpperCase(), state.settings);
    }
  }

  async function load() {
    if (!api) {
      setFeedback("API client unavailable.", "error");
      return;
    }
    if (state.loading) return;
    state.loading = true;
    try {
      const settings = await api.getAutonomousSettings();
      render(settings);
      setFeedback("", "");
    } catch (error) {
      setFeedback(errorText(error), "error");
    } finally {
      state.loading = false;
    }
  }

  function save() {
    const topicNode = byId("autonomous-topic");
    const selectNode = byId("autonomous-frequency-select");
    const topic = topicNode && typeof topicNode.value === "string" ? topicNode.value.trim() : "";
    const frequency = selectNode ? Number(selectNode.value) : NaN;

    if (topic.length > 500) {
      setFeedback("Research topic must be 500 characters or fewer.", "error");
      return;
    }
    if (!ALLOWED_FREQUENCIES.includes(frequency)) {
      setFeedback("Select a supported discovery frequency.", "error");
      return;
    }
    return runAction(() => api.configureAutonomous({ topic, frequency_seconds: frequency }), "Configuration saved.");
  }

  function enable() {
    return runAction(() => api.enableAutonomous(), "Autonomous research enabled.");
  }

  function pause() {
    return runAction(() => api.pauseAutonomous(), "Autonomous research paused.");
  }

  function resume() {
    return runAction(() => api.resumeAutonomous(), "Autonomous research resumed.");
  }

  function disable() {
    return runAction(() => api.disableAutonomous(), "Autonomous research disabled.");
  }

  function bind() {
    const bindings = [
      ["autonomous-save-btn", save],
      ["autonomous-enable-btn", enable],
      ["autonomous-pause-btn", pause],
      ["autonomous-resume-btn", resume],
      ["autonomous-disable-btn", disable],
    ];
    bindings.forEach(([id, handler]) => {
      const button = byId(id);
      if (button) button.addEventListener("click", handler);
    });
  }

  bind();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", load);
  } else {
    load();
  }

  window.ScholarFlowAutonomousPanel = {
    load,
    render,
    save,
    enable,
    pause,
    resume,
    disable,
    state,
  };
})();