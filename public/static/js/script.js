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

  // In-app reminder polling, bell chime, and browser notifications
  let sharedAudioCtx = null;

  function ensureAudioContext() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;
    if (!sharedAudioCtx) {
      sharedAudioCtx = new AudioCtx();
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
  }

  function playReminderBell(urgent) {
    if (isBellMuted()) return;
    const ctx = ensureAudioContext();
    if (!ctx) return;
    try {
      const now = ctx.currentTime;
      const pattern = urgent
        ? [
            { freq: 880, offset: 0.0, dur: 0.22 },
            { freq: 1174.66, offset: 0.18, dur: 0.24 },
            { freq: 1318.51, offset: 0.36, dur: 0.34 },
            { freq: 880, offset: 0.78, dur: 0.22 },
            { freq: 1174.66, offset: 0.96, dur: 0.24 },
            { freq: 1318.51, offset: 1.14, dur: 0.42 },
          ]
        : [
            { freq: 783.99, offset: 0.0, dur: 0.22 },
            { freq: 1046.5, offset: 0.2, dur: 0.35 },
          ];

      pattern.forEach(function (tone) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(tone.freq, now + tone.offset);
        gain.gain.setValueAtTime(0.001, now + tone.offset);
        gain.gain.exponentialRampToValueAtTime(0.28, now + tone.offset + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + tone.offset + tone.dur);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + tone.offset);
        osc.stop(now + tone.offset + tone.dur + 0.02);
      });
    } catch (_e) {
      // Ignore audio playback issues if blocked by browser policy
    }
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

  function getLocalNowParam() {
    const d = new Date();
    const pad = function (n) {
      return String(n).padStart(2, "0");
    };
    return (
      d.getFullYear() +
      "-" +
      pad(d.getMonth() + 1) +
      "-" +
      pad(d.getDate()) +
      " " +
      pad(d.getHours()) +
      ":" +
      pad(d.getMinutes())
    );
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

  if (toastContainer) {
    const shownKeys = loadShownKeys();

    async function checkDueReminders() {
      try {
        const url = "/reminders/due?local_now=" + encodeURIComponent(getLocalNowParam());
        const resp = await fetch(url, {
          headers: { Accept: "application/json" },
        });
        if (!resp.ok) return;
        const data = await resp.json();
        if (!data.due || !Array.isArray(data.due)) return;

        let rangInBatch = false;

        data.due.forEach(function (item) {
          const isDueNow = Boolean(item.is_due_now || item.is_overdue);
          const stage = isDueNow ? "now" : "soon";
          const key = `${item.id}_${item.reminder_date}_${item.reminder_time}_${stage}`;
          if (shownKeys.has(key)) return;
          shownKeys.add(key);
          saveShownKeys(shownKeys);

          const statusNote = item.is_overdue
            ? "Reminder time passed"
            : item.is_due_now
            ? "Medicine Time Now"
            : "Upcoming reminder";

          if (!rangInBatch) {
            playReminderBell(isDueNow);
            rangInBatch = true;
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
      } catch (_err) {
        // Ignore transient polling errors
      }
    }

    triggerDueCheck = checkDueReminders;
    checkDueReminders();
    setInterval(checkDueReminders, 15000);
  }

  window.MedReminderAlerts = {
    testBell: function () {
      setBellMuted(false);
      ensureAudioContext();
      playReminderBell(true);
    },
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
