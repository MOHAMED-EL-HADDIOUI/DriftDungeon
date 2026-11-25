(() => {
  "use strict";

  const root = document.documentElement;
  const themeButton = document.querySelector("[data-theme-toggle]");
  const status = document.querySelector("#copy-status");
  let savedTheme = null;
  try {
    savedTheme = window.localStorage.getItem("driftdungeon-theme");
  } catch (_) {
    // Storage can be unavailable for local files or restricted browser profiles.
  }
  const initialTheme = savedTheme === "light" || savedTheme === "dark"
    ? savedTheme
    : window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";

  function setTheme(theme) {
    root.dataset.theme = theme;
    if (themeButton) {
      const next = theme === "dark" ? "light" : "dark";
      themeButton.setAttribute("aria-label", `Switch color theme to ${next} mode`);
      themeButton.setAttribute("title", `Switch to ${next} mode`);
      themeButton.setAttribute("aria-pressed", String(theme === "light"));
      themeButton.querySelector(".theme-icon-sun").hidden = theme === "light";
      themeButton.querySelector(".theme-icon-moon").hidden = theme === "dark";
    }
  }

  setTheme(initialTheme);
  if (themeButton) {
    themeButton.addEventListener("click", () => {
      const theme = root.dataset.theme === "dark" ? "light" : "dark";
      setTheme(theme);
      try {
        window.localStorage.setItem("driftdungeon-theme", theme);
      } catch (_) {
        // Theme switching still works when persistence is unavailable.
      }
    });
  }

  const filterButtons = document.querySelectorAll("[data-filter]");
  const assertions = document.querySelectorAll("[data-assertion]");
  const filterSummary = document.querySelector("#filter-summary");
  const emptyFilter = document.querySelector("#filter-empty");

  filterButtons.forEach((button) => {
    button.addEventListener("click", () => {
      const filter = button.dataset.filter;
      let visible = 0;
      filterButtons.forEach((item) => item.setAttribute("aria-pressed", String(item === button)));
      assertions.forEach((card) => {
        const show = filter === "all" || card.dataset.outcome === filter;
        card.hidden = !show;
        if (show) visible += 1;
      });
      if (filterSummary) {
        filterSummary.textContent = `${visible} ${filter === "all" ? "total" : filter} ${visible === 1 ? "check" : "checks"}`;
      }
      if (emptyFilter) emptyFilter.hidden = visible !== 0;
    });
  });

  function announce(message, state) {
    if (!status) return;
    status.textContent = message;
    status.className = `copy-status ${state}`;
  }

  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const field = document.createElement("textarea");
    field.value = text;
    field.setAttribute("readonly", "");
    field.style.position = "fixed";
    field.style.opacity = "0";
    document.body.appendChild(field);
    field.select();
    const copied = document.execCommand("copy");
    field.remove();
    if (!copied) throw new Error("Clipboard unavailable");
  }

  document.querySelectorAll("[data-copy-target]").forEach((button) => {
    button.addEventListener("click", async () => {
      const target = document.getElementById(button.dataset.copyTarget);
      if (!target || button.getAttribute("aria-busy") === "true") return;
      const label = button.querySelector(".copy-label");
      const original = label ? label.textContent : "Copy";
      button.setAttribute("aria-busy", "true");
      button.dataset.copyState = "loading";
      if (label) label.textContent = "Copying…";
      announce("Copying command…", "");
      try {
        await copyText(target.textContent.trim());
        button.dataset.copyState = "success";
        if (label) label.textContent = "Copied";
        announce("Command copied to clipboard.", "success");
      } catch (_) {
        button.dataset.copyState = "error";
        if (label) label.textContent = "Select manually";
        announce("Clipboard unavailable. Select the command above and copy it manually.", "error");
        const selection = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(target);
        selection.removeAllRanges();
        selection.addRange(range);
        target.focus();
      } finally {
        button.removeAttribute("aria-busy");
        window.setTimeout(() => {
          button.dataset.copyState = "";
          if (label) label.textContent = original;
        }, 2400);
      }
    });
  });
})();
