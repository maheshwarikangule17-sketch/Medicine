document.addEventListener("DOMContentLoaded", function () {
  // Mobile sidebar drawer toggle
  const menuBtn = document.getElementById("mobileMenuBtn");
  const sidebar = document.getElementById("appSidebar");
  const overlay = document.getElementById("sidebarOverlay");

  function closeSidebar() {
    if (sidebar) sidebar.classList.remove("open");
    if (overlay) overlay.classList.remove("open");
  }

  if (menuBtn && sidebar && overlay) {
    menuBtn.addEventListener("click", function () {
      sidebar.classList.toggle("open");
      overlay.classList.toggle("open");
    });
    overlay.addEventListener("click", closeSidebar);
  }

  // Dismissible alerts
  document.querySelectorAll(".alert-close").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const alertBox = btn.closest(".alert");
      if (alertBox) alertBox.remove();
    });
  });

  // Show/hide password eye toggle for all password fields
  const eyeOpenSvg =
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7Z"/>' +
    '<circle cx="12" cy="12" r="3"/>' +
    "</svg>";
  const eyeOffSvg =
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-7 0-11-7-11-7a21.77 21.77 0 0 1 5.06-5.94"/>' +
    '<path d="M9.9 4.24A10.94 10.94 0 0 1 12 4c7 0 11 7 11 7a21.8 21.8 0 0 1-2.16 3.19"/>' +
    '<path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/>' +
    '<line x1="1" y1="1" x2="23" y2="23"/>' +
    "</svg>";

  document.querySelectorAll('input[type="password"]').forEach(function (input) {
    if (!input.parentNode || input.parentNode.classList.contains("password-input-wrap")) return;
    const wrap = document.createElement("div");
    wrap.className = "password-input-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "password-toggle-btn";
    toggleBtn.setAttribute("aria-label", "Show password");
    toggleBtn.setAttribute("aria-pressed", "false");
    toggleBtn.title = "Show password";
    toggleBtn.innerHTML = eyeOpenSvg;

    toggleBtn.addEventListener("click", function () {
      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      toggleBtn.innerHTML = showing ? eyeOpenSvg : eyeOffSvg;
      toggleBtn.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      toggleBtn.setAttribute("aria-pressed", showing ? "false" : "true");
      toggleBtn.title = showing ? "Show password" : "Hide password";
    });

    wrap.appendChild(toggleBtn);
  });

  // In-app reminder polling, loud alarm ringtone, voice announcement, and browser notifications
  let sharedAudioCtx = null;
  let sharedCompressor = null;
  let activeAlarmTimer = null;
  let activeAlarmStopTimeout = null;

  function ensureAudioContext() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;
    if (!sharedAudioCtx) {
      sharedAudioCtx = new AudioCtx();
      if (sharedAudioCtx.createDynamicsCompressor) {
        sharedCompressor = sharedAudioCtx.createDynamicsCompressor();
        sharedCompressor.threshold.setValueAtTime(-12, sharedAudioCtx.currentTime);
        sharedCompressor.ratio.setValueAtTime(6, sharedAudioCtx.currentTime);
        sharedCompressor.connect(sharedAudioCtx.destination);
      }
    }
    if (sharedAudioCtx.state === "suspended") {
      sharedAudioCtx.resume().catch(function () {});
    }
    return sharedAudioCtx;
  }

  ["pointerdown", "keydown", "touchstart"].forEach(function (evtName) {
    document.addEventListener(evtName, ensureAudioContext, { passive: true });
  });

  function isBellMuted() {
    try {
      return localStorage.getItem("medBellMuted") === "1";
    } catch (_e) {
      return false;
    }
  }

  function setBellMuted(muted) {
    try {
      localStorage.setItem("medBellMuted", muted ? "1" : "0");
    } catch (_e) {
      // Ignore storage failures
    }
    if (muted) stopAlarmLoop();
  }

  function isVoiceAlertEnabled() {
    try {
      return localStorage.getItem("medVoiceAlert") !== "0";
    } catch (_e) {
      return true;
    }
  }

  function setVoiceAlertEnabled(enabled) {
    try {
      localStorage.setItem("medVoiceAlert", enabled ? "1" : "0");
    } catch (_e) {
      // Ignore storage failures
    }
  }

  function getRingtoneStyle() {
    try {
      return localStorage.getItem("medRingtoneStyle") || "alarm";
    } catch (_e) {
      return "alarm";
    }
  }

  function setRingtoneStyle(style) {
    try {
      localStorage.setItem("medRingtoneStyle", style || "alarm");
    } catch (_e) {
      // Ignore storage failures
    }
  }

  function speakReminderMessage(item) {
    if (!isVoiceAlertEnabled() || isBellMuted() || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
      const msg =
        "Medicine reminder! It is time to take " +
        (item.medicine_name || "your medicine") +
        (item.instructions ? ". Instructions: " + item.instructions : "");
      const utter = new SpeechSynthesisUtterance(msg);
      utter.volume = 1.0;
      utter.rate = 0.95;
      utter.pitch = 1.05;
      window.speechSynthesis.speak(utter);
    } catch (_e) {
      // Ignore speech synthesis failures
    }
  }

  function playRingtoneOnce(urgent, styleOverride) {
    if (isBellMuted()) return;
    const ctx = ensureAudioContext();
    if (!ctx) return;
    const style = styleOverride || getRingtoneStyle();
    const dest = sharedCompressor || ctx.destination;

    try {
      const now = ctx.currentTime;
      let pattern;
      let waveType = "triangle";

      if (!urgent) {
        waveType = "sine";
        pattern = [
          { freq: 880, offset: 0.0, dur: 0.22, gain: 0.45 },
          { freq: 1174.66, offset: 0.2, dur: 0.32, gain: 0.45 },
        ];
      } else if (style === "melody") {
        waveType = "triangle";
        pattern = [
          { freq: 880, offset: 0.0, dur: 0.18, gain: 0.85 },
          { freq: 1108.73, offset: 0.16, dur: 0.18, gain: 0.85 },
          { freq: 1318.51, offset: 0.32, dur: 0.2, gain: 0.9 },
          { freq: 1760, offset: 0.5, dur: 0.35, gain: 0.9 },
          { freq: 1318.51, offset: 0.9, dur: 0.18, gain: 0.85 },
          { freq: 1760, offset: 1.08, dur: 0.42, gain: 0.92 },
        ];
      } else if (style === "bell") {
        waveType = "sine";
        pattern = [
          { freq: 1046.5, offset: 0.0, dur: 0.45, gain: 0.9 },
          { freq: 1567.98, offset: 0.0, dur: 0.45, gain: 0.65 },
          { freq: 1046.5, offset: 0.55, dur: 0.45, gain: 0.9 },
          { freq: 1567.98, offset: 0.55, dur: 0.45, gain: 0.65 },
          { freq: 1046.5, offset: 1.1, dur: 0.55, gain: 0.92 },
          { freq: 1567.98, offset: 1.1, dur: 0.55, gain: 0.65 },
        ];
      } else {
        // Classic loud dual-burst alarm ringtone
        waveType = "sawtooth";
        pattern = [
          { freq: 960, offset: 0.0, dur: 0.14, gain: 0.82 },
          { freq: 1280, offset: 0.14, dur: 0.14, gain: 0.85 },
          { freq: 960, offset: 0.28, dur: 0.14, gain: 0.82 },
          { freq: 1280, offset: 0.42, dur: 0.18, gain: 0.88 },
          { freq: 960, offset: 0.82, dur: 0.14, gain: 0.82 },
          { freq: 1280, offset: 0.96, dur: 0.14, gain: 0.85 },
          { freq: 960, offset: 1.1, dur: 0.14, gain: 0.82 },
          { freq: 1280, offset: 1.24, dur: 0.22, gain: 0.9 },
        ];
      }

      pattern.forEach(function (tone) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = waveType;
        osc.frequency.setValueAtTime(tone.freq, now + tone.offset);
        gain.gain.setValueAtTime(0.001, now + tone.offset);
        gain.gain.exponentialRampToValueAtTime(tone.gain, now + tone.offset + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + tone.offset + tone.dur);
        osc.connect(gain);
        gain.connect(dest);
        osc.start(now + tone.offset);
        osc.stop(now + tone.offset + tone.dur + 0.03);
      });
    } catch (_e) {
      // Ignore audio playback issues if blocked by browser policy
    }
  }

  function stopAlarmLoop() {
    if (activeAlarmTimer) {
      clearInterval(activeAlarmTimer);
      activeAlarmTimer = null;
    }
    if (activeAlarmStopTimeout) {
      clearTimeout(activeAlarmStopTimeout);
      activeAlarmStopTimeout = null;
    }
    if ("speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
      } catch (_e) {}
    }
    const existingBanner = document.getElementById("activeAlarmBanner");
    if (existingBanner) existingBanner.remove();
  }

  function showActiveAlarmBanner(item, statusNote) {
    const existing = document.getElementById("activeAlarmBanner");
    if (existing) existing.remove();

    const banner = document.createElement("div");
    banner.id = "activeAlarmBanner";
    banner.setAttribute("role", "alertdialog");
    banner.style.cssText =
      "position:fixed;inset:0;background:rgba(15,41,66,0.65);z-index:9999;display:flex;align-items:center;justify-content:center;padding:16px;";
    banner.innerHTML = `
      <div style="background:#ffffff;border-radius:14px;max-width:460px;width:100%;padding:24px;box-shadow:0 20px 50px rgba(0,0,0,0.3);border-top:6px solid #dc2626;">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:10px;">
          <span style="display:inline-flex;align-items:center;justify-content:center;width:42px;height:42px;border-radius:50%;background:#fee2e2;color:#b91c1c;font-size:1.3rem;font-weight:700;">&#9200;</span>
          <div>
            <div style="font-size:0.78rem;font-weight:700;text-transform:uppercase;color:#dc2626;letter-spacing:0.04em;">${escapeHtml(statusNote)}</div>
            <h3 style="margin:2px 0 0;color:#0f2942;font-size:1.25rem;">${escapeHtml(item.medicine_name)}</h3>
          </div>
        </div>
        <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px;margin:12px 0;font-size:0.9rem;color:#334155;">
          <div><strong>Scheduled:</strong> ${escapeHtml(item.reminder_date)} at ${escapeHtml(item.reminder_time)} (${escapeHtml(item.frequency)})</div>
          <div style="margin-top:6px;"><strong>Instructions:</strong> ${escapeHtml(item.instructions)}</div>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:16px;">
          <button type="button" id="stopAlarmBtn" class="btn btn-danger" style="flex:1;background:#dc2626;color:#fff;border:none;padding:10px 14px;border-radius:8px;font-weight:700;cursor:pointer;">
            Stop Alarm &amp; Dismiss
          </button>
          <a href="/reminders" class="btn btn-outline" style="padding:10px 14px;border-radius:8px;text-decoration:none;border:1px solid #cbd5e1;color:#0f2942;font-weight:600;">
            Open Reminders
          </a>
        </div>
      </div>
    `;
    document.body.appendChild(banner);
    const stopBtn = banner.querySelector("#stopAlarmBtn");
    if (stopBtn) {
      stopBtn.addEventListener("click", stopAlarmLoop);
    }
  }

  function startAlarmLoop(item, statusNote) {
    stopAlarmLoop();
    showActiveAlarmBanner(item, statusNote);
    playRingtoneOnce(true);
    speakReminderMessage(item);

    let cycleCount = 0;
    activeAlarmTimer = setInterval(function () {
      cycleCount += 1;
      if (cycleCount >= 10 || isBellMuted()) {
        clearInterval(activeAlarmTimer);
        activeAlarmTimer = null;
        return;
      }
      playRingtoneOnce(true);
      if (cycleCount % 3 === 0) {
        speakReminderMessage(item);
      }
    }, 2400);

    activeAlarmStopTimeout = setTimeout(function () {
      if (activeAlarmTimer) {
        clearInterval(activeAlarmTimer);
        activeAlarmTimer = null;
      }
    }, 28000);
  }

  function showDesktopNotification(title, body, tag) {
    if (!("Notification" in window) || Notification.permission !== "granted") {
      return;
    }
    try {
      new Notification(title, {
        body: body,
        tag: tag,
        requireInteraction: true,
      });
    } catch (_e) {
      // Ignore browser notification errors
    }
  }

  function getLocalNowParts() {
    const d = new Date();
    const pad = function (n) {
      return String(n).padStart(2, "0");
    };
    const dateStr = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
    const timeStr = pad(d.getHours()) + ":" + pad(d.getMinutes());
    return { dateStr: dateStr, timeStr: timeStr, full: dateStr + " " + timeStr };
  }

  function getLocalNowParam() {
    return getLocalNowParts().full;
  }

  function loadShownKeys() {
    try {
      const raw = sessionStorage.getItem("medAlertShownKeys");
      return raw ? new Set(JSON.parse(raw)) : new Set();
    } catch (_e) {
      return new Set();
    }
  }

  function saveShownKeys(keySet) {
    try {
      sessionStorage.setItem("medAlertShownKeys", JSON.stringify(Array.from(keySet).slice(-50)));
    } catch (_e) {
      // Ignore storage errors
    }
  }

  const toastContainer = document.getElementById("reminderToastContainer");
  let triggerDueCheck = function () {};
  let cachedDueReminders = [];

  if (toastContainer) {
    const shownKeys = loadShownKeys();

    function processDueList(items) {
      let alarmStartedInBatch = false;
      const nowParts = getLocalNowParts();

      items.forEach(function (item) {
        const clientDueNow =
          item.reminder_date < nowParts.dateStr ||
          (item.reminder_date === nowParts.dateStr && item.reminder_time <= nowParts.timeStr);
        const isDueNow = Boolean(item.is_due_now || item.is_overdue || clientDueNow);
        const stage = isDueNow ? "now" : "soon";
        const key = `${item.id}_${item.reminder_date}_${item.reminder_time}_${stage}`;
        if (shownKeys.has(key)) return;
        shownKeys.add(key);
        saveShownKeys(shownKeys);

        const statusNote = item.is_overdue
          ? "Reminder time passed"
          : isDueNow
          ? "Medicine Time Now"
          : "Upcoming reminder";

        if (isDueNow && !alarmStartedInBatch) {
          startAlarmLoop(item, statusNote);
          alarmStartedInBatch = true;
        } else if (!isDueNow && !alarmStartedInBatch) {
          playRingtoneOnce(false);
        }

        showDesktopNotification(
          `${statusNote}: ${item.medicine_name}`,
          `${item.reminder_date} at ${item.reminder_time} (${item.frequency}) — ${item.instructions}`,
          key
        );

        const toast = document.createElement("div");
        toast.className = "reminder-toast";
        toast.innerHTML = `
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;">
            <div>
              <strong>${escapeHtml(statusNote)}: ${escapeHtml(item.medicine_name)}</strong>
              <div>${escapeHtml(item.reminder_date)} at ${escapeHtml(item.reminder_time)} (${escapeHtml(item.frequency)})</div>
              <div style="margin-top:4px;color:#cbd5e1;">${escapeHtml(item.instructions)}</div>
            </div>
            <button type="button" aria-label="Close notification" style="background:none;border:none;color:#fff;font-size:1.1rem;cursor:pointer;">&times;</button>
          </div>
        `;
        toast.querySelector("button").addEventListener("click", function () {
          toast.remove();
        });
        toastContainer.appendChild(toast);
      });
    }

    async function checkDueReminders() {
      try {
        const url = "/reminders/due?local_now=" + encodeURIComponent(getLocalNowParam());
        const resp = await fetch(url, {
          headers: { Accept: "application/json" },
        });
        if (!resp.ok) return;
        const data = await resp.json();
        if (!data.due || !Array.isArray(data.due)) return;
        cachedDueReminders = data.due;
        processDueList(cachedDueReminders);
      } catch (_err) {
        // Ignore transient polling errors
      }
    }

    triggerDueCheck = checkDueReminders;
    checkDueReminders();
    setInterval(checkDueReminders, 15000);
    // Check exact scheduled minute every second against cached due reminders
    setInterval(function () {
      if (cachedDueReminders.length > 0) {
        processDueList(cachedDueReminders);
      }
    }, 1000);
  }

  window.MedReminderAlerts = {
    testBell: function (styleOverride) {
      setBellMuted(false);
      ensureAudioContext();
      playRingtoneOnce(true, styleOverride);
      speakReminderMessage({
        medicine_name: "Test Medicine Reminder",
        instructions: "Alarm sound and voice alert are active",
      });
    },
    stopAlarm: stopAlarmLoop,
    requestNotifications: async function () {
      if (!("Notification" in window)) return "unsupported";
      if (Notification.permission === "granted") return "granted";
      try {
        return await Notification.requestPermission();
      } catch (_e) {
        return Notification.permission || "denied";
      }
    },
    isMuted: isBellMuted,
    setMuted: setBellMuted,
    getRingtone: getRingtoneStyle,
    setRingtone: setRingtoneStyle,
    isVoiceEnabled: isVoiceAlertEnabled,
    setVoiceEnabled: setVoiceAlertEnabled,
    checkNow: triggerDueCheck,
  };
});

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("open");
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("open");
}
