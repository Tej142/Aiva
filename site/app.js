/* AIVA Public Download Page — Release Manifest Hydration, Checksum Copy & FAQ Accordion */

(function () {
  "use strict";

  async function fetchReleaseManifest() {
    var endpoints = ["/api/releases/latest", "/latest.json", "/releases.json"];
    for (var i = 0; i < endpoints.length; i++) {
      try {
        var resp = await fetch(endpoints[i], { cache: "no-store" });
        if (resp.ok) {
          var data = await resp.json();
          if (data && data.platforms) {
            return data;
          }
        }
      } catch (_err) {
        // Try next manifest endpoint
      }
    }
    return null;
  }

  function setButtonPlaceholder(btn, label, note) {
    if (!btn) return;
    btn.removeAttribute("href");
    btn.removeAttribute("download");
    btn.setAttribute("aria-disabled", "true");
    btn.classList.remove("btn-primary");
    btn.classList.add("btn-placeholder");
    if (note) {
      btn.setAttribute("title", note);
    }
    var span = btn.querySelector("[data-btn-label]");
    if (span) {
      span.textContent = label;
    } else {
      btn.textContent = label;
    }
  }

  function setButtonActive(btn, url, filename, label) {
    if (!btn) return;
    btn.setAttribute("href", url);
    btn.setAttribute("download", filename || "");
    btn.setAttribute("aria-disabled", "false");
    btn.removeAttribute("title");
    btn.classList.remove("btn-placeholder");
    btn.classList.add("btn-primary");
    var span = btn.querySelector("[data-btn-label]");
    if (span) {
      span.textContent = label;
    } else {
      btn.textContent = label;
    }
  }

  function applyPlatformData(platformKey, entry) {
    var hasUrl = Boolean(entry && entry.url);
    var version = entry && entry.version ? "v" + entry.version : "Coming soon";
    var sizeHuman = entry && entry.size_human ? entry.size_human : "—";
    var releaseDate = entry && entry.release_date ? entry.release_date : "Pending";
    var requirements =
      entry && entry.requirements
        ? entry.requirements
        : platformKey === "windows"
        ? "Windows 10 and 11"
        : "Android 8.0 and up";
    var notes =
      entry && entry.notes
        ? entry.notes
        : platformKey === "android"
        ? "The Android app is on its way."
        : "Desktop companion agent.";

    var btns = document.querySelectorAll('[data-platform-btn="' + platformKey + '"]');
    btns.forEach(function (btn) {
      if (hasUrl) {
        var activeLabel = platformKey === "windows" ? "Download for Windows" : "Download for Android";
        setButtonActive(btn, entry.url, entry.filename, activeLabel);
      } else {
        var comingLabel = platformKey === "android" ? "Android: coming soon" : "Windows: coming soon";
        setButtonPlaceholder(btn, comingLabel, notes);
      }
    });

    if (platformKey === "windows") {
      var heroMeta = document.getElementById("hero-win-meta");
      if (heroMeta) {
        heroMeta.textContent = hasUrl ? version + " · " + sizeHuman : "Preparing Windows release";
      }
    } else if (platformKey === "android") {
      var heroAndroidMeta = document.getElementById("hero-android-meta");
      if (heroAndroidMeta) {
        heroAndroidMeta.textContent = hasUrl ? version + " · " + sizeHuman : notes;
      }
    }

    var card = document.querySelector('[data-platform-card="' + platformKey + '"]');
    if (!card) return;

    var statusTag = card.querySelector('[data-field="status"]');
    if (statusTag) {
      statusTag.textContent = hasUrl ? "Available" : "Coming soon";
    }

    var vEl = card.querySelector('[data-field="version"]');
    if (vEl) vEl.textContent = version;

    var sEl = card.querySelector('[data-field="size"]');
    if (sEl) sEl.textContent = sizeHuman;

    var dEl = card.querySelector('[data-field="release_date"]');
    if (dEl) dEl.textContent = releaseDate;

    var rEl = card.querySelector('[data-field="requirements"]');
    if (rEl) rEl.textContent = requirements;

    var nEl = card.querySelector('[data-field="notes"]');
    if (nEl) nEl.textContent = notes;

    var checksumBox = card.querySelector("[data-checksum-box]");
    var placeholderBox = card.querySelector("[data-placeholder-box]");
    if (hasUrl && entry.sha256) {
      if (checksumBox) checksumBox.hidden = false;
      if (placeholderBox) placeholderBox.hidden = true;
      var hashEl = card.querySelector('[data-field="sha256"]');
      if (hashEl) hashEl.textContent = entry.sha256;
      var cmdEl = card.querySelector('[data-field="verify_cmd"]');
      if (cmdEl) {
        var fname = entry.filename || "AIVA-Setup.exe";
        cmdEl.textContent = "Get-FileHash .\\" + fname + " -Algorithm SHA256";
      }
      var copyBtn = card.querySelector("[data-copy-hash]");
      if (copyBtn) {
        copyBtn.dataset.hash = entry.sha256;
      }
    } else {
      if (checksumBox) checksumBox.hidden = true;
      if (placeholderBox) placeholderBox.hidden = false;
    }
  }

  function setupCopyButtons() {
    var copyBtns = document.querySelectorAll("[data-copy-hash]");
    copyBtns.forEach(function (btn) {
      btn.addEventListener("click", async function () {
        var hash = btn.dataset.hash || "";
        if (!hash) return;
        var copied = false;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          try {
            await navigator.clipboard.writeText(hash);
            copied = true;
          } catch (_e) {
            copied = false;
          }
        }
        if (!copied) {
          var ta = document.createElement("textarea");
          ta.value = hash;
          ta.setAttribute("readonly", "");
          ta.style.position = "absolute";
          ta.style.left = "-9999px";
          document.body.appendChild(ta);
          ta.select();
          try {
            copied = document.execCommand("copy");
          } catch (_e2) {
            copied = false;
          }
          document.body.removeChild(ta);
        }
        var original = btn.dataset.defaultLabel || "Copy";
        btn.textContent = copied ? "Copied" : "Failed";
        setTimeout(function () {
          btn.textContent = original;
        }, 1800);
      });
    });
  }

  function setupFaqAccordion() {
    var triggers = document.querySelectorAll(".faq-trigger");
    triggers.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var expanded = btn.getAttribute("aria-expanded") === "true";
        var panelId = btn.getAttribute("aria-controls");
        var panel = panelId ? document.getElementById(panelId) : null;
        btn.setAttribute("aria-expanded", expanded ? "false" : "true");
        if (panel) {
          panel.hidden = expanded;
        }
      });
    });
  }

  function preventDisabledAnchorNav() {
    document.addEventListener("click", function (ev) {
      var target = ev.target && ev.target.closest ? ev.target.closest('[aria-disabled="true"]') : null;
      if (target) {
        ev.preventDefault();
      }
    });
  }

  async function init() {
    setupCopyButtons();
    setupFaqAccordion();
    preventDisabledAnchorNav();

    var manifest = await fetchReleaseManifest();
    if (manifest && manifest.platforms) {
      applyPlatformData("windows", manifest.platforms.windows || null);
      applyPlatformData("android", manifest.platforms.android || null);
    } else {
      applyPlatformData("windows", null);
      applyPlatformData("android", null);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
