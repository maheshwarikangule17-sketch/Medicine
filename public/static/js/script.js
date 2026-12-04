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

  // In-app reminder polling while the application is open
  const toastContainer = document.getElementById("reminderToastContainer");
  if (toastContainer) {
    const shownKeys = new Set();

    async function checkDueReminders() {
      try {
        const resp = await fetch("/api/reminders/due", {
          headers: { Accept: "application/json" },
        });
        if (!resp.ok) return;
        const data = await resp.json();
        if (!data.due || !Array.isArray(data.due)) return;

        data.due.forEach(function (item) {
          const key = `${item.id}_${item.reminder_date}_${item.reminder_time}`;
          if (shownKeys.has(key)) return;
          shownKeys.add(key);

          const toast = document.createElement("div");
          toast.className = "reminder-toast";
          const statusNote = item.is_overdue
            ? "Scheduled time passed"
            : "Upcoming reminder";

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

    checkDueReminders();
    setInterval(checkDueReminders, 30000);
  }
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
