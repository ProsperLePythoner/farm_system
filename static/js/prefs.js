/*
 * Preferences dropdown (topbar): appearance + email notification toggles.
 * Markup: templates/base/prefs_dialog.html. Display choices are stored by
 * prefs-init.js (this browser); email choices are saved to the account through
 * the notifications preferences endpoint.
 */
(function () {
    "use strict";

    var menu = document.getElementById("prefs-menu");
    var backdrop = document.getElementById("prefs-backdrop");
    var openButton = document.getElementById("prefs-open");

    if (!menu || !backdrop || !openButton || !window.FarmPrefs) {
        return;
    }

    var closeButton = document.getElementById("prefs-close");
    var resetButton = document.getElementById("prefs-reset");
    var emailBox = document.getElementById("prefs-email");
    var statusLine = document.getElementById("prefs-status");
    var csrf = menu.querySelector('input[name="csrfmiddlewaretoken"]');
    var emailLoaded = false;

    // The button is hidden in the HTML and only shown once it can work.
    openButton.hidden = false;
    openButton.setAttribute("aria-controls", "prefs-menu");
    openButton.setAttribute("aria-expanded", "false");

    function setStatus(text) {
        statusLine.textContent = text || "";
    }

    function syncRadios() {
        var prefs = window.FarmPrefs.get();
        menu.querySelectorAll('input[type="radio"]').forEach(function (radio) {
            radio.checked = prefs[radio.name] === radio.value;
        });
    }

    function openMenu() {
        syncRadios();
        backdrop.hidden = false;
        menu.hidden = false;
        openButton.setAttribute("aria-expanded", "true");
        if (!emailLoaded && emailBox) {
            loadEmailSettings();
        }
        var checked = menu.querySelector('input[type="radio"]:checked');
        if (checked) {
            checked.focus();
        }
    }

    function closeMenu(returnFocus) {
        menu.hidden = true;
        backdrop.hidden = true;
        openButton.setAttribute("aria-expanded", "false");
        if (returnFocus) {
            openButton.focus();
        }
    }

    openButton.addEventListener("click", function () {
        if (menu.hidden) {
            openMenu();
        } else {
            closeMenu(false);
        }
    });

    closeButton.addEventListener("click", function () { closeMenu(true); });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !menu.hidden) {
            closeMenu(true);
        }
    });

    // A click anywhere outside the menu and its button closes it.
    document.addEventListener("click", function (event) {
        if (menu.hidden) {
            return;
        }
        if (!menu.contains(event.target) && !openButton.contains(event.target)) {
            closeMenu(false);
        }
    });

    // Display choices apply immediately; there is no Save button to forget.
    menu.addEventListener("change", function (event) {
        var target = event.target;
        if (target && target.type === "radio") {
            window.FarmPrefs.set(target.name, target.value);
        }
    });

    resetButton.addEventListener("click", function () {
        window.FarmPrefs.reset();
        syncRadios();
        setStatus("Appearance reset.");
    });

    // ---- Email notification toggles ------------------------------------------

    function request(method, body) {
        var options = {
            method: method,
            credentials: "same-origin",
            headers: { "Accept": "application/json" }
        };
        if (body) {
            options.headers["Content-Type"] = "application/json";
            options.headers["X-CSRFToken"] = csrf ? csrf.value : "";
            options.body = JSON.stringify(body);
        }
        return fetch(menu.dataset.url, options).then(function (response) {
            if (!response.ok) {
                throw new Error("Request failed: " + response.status);
            }
            return response.json();
        });
    }

    function switchRow(key, label, description, checked, disabled) {
        var row = document.createElement("div");
        row.className = "switch-row";

        var text = document.createElement("span");
        text.className = "switch-text";
        var title = document.createElement("span");
        title.className = "switch-title";
        title.textContent = label;
        var desc = document.createElement("span");
        desc.className = "switch-desc";
        desc.textContent = description;
        title.id = "prefs-switch-title-" + key;
        desc.id = "prefs-switch-desc-" + key;
        text.appendChild(title);
        text.appendChild(desc);

        var input = document.createElement("input");
        input.type = "checkbox";
        input.className = "switch";
        input.setAttribute("role", "switch");
        input.setAttribute("aria-labelledby", title.id);
        input.setAttribute("aria-describedby", desc.id);
        input.dataset.category = key;
        input.checked = checked;
        input.disabled = disabled;

        var control = document.createElement("label");
        control.className = "switch-control" + (disabled ? " is-disabled" : "");
        control.appendChild(input);
        var track = document.createElement("span");
        track.className = "switch-track";
        track.setAttribute("aria-hidden", "true");
        control.appendChild(track);

        row.appendChild(text);
        row.appendChild(control);
        return row;
    }

    function render(state) {
        emailBox.textContent = "";

        if (!state.email) {
            var note = document.createElement("p");
            note.className = "switch-note";
            note.textContent = "Your account has no email address, so no emails can be sent to you. Add one in your profile.";
            emailBox.appendChild(note);
        } else {
            var who = document.createElement("p");
            who.className = "switch-note";
            who.textContent = "Sent to " + state.email;
            emailBox.appendChild(who);
        }

        emailBox.appendChild(switchRow(
            "all", "All email notifications", "Turn off to pause every email.",
            state.all_enabled, false
        ));
        state.categories.forEach(function (category) {
            emailBox.appendChild(switchRow(
                category.key,
                category.label,
                category.description,
                category.enabled && state.all_enabled,
                !state.all_enabled
            ));
        });
    }

    function loadEmailSettings() {
        request("GET").then(function (state) {
            emailLoaded = true;
            render(state);
        }).catch(function () {
            emailBox.textContent = "";
            var failed = document.createElement("p");
            failed.className = "switch-note";
            failed.textContent = "Could not load your email settings. Close and reopen this menu to retry.";
            emailBox.appendChild(failed);
        });
    }

    emailBox && emailBox.addEventListener("change", function (event) {
        var input = event.target;
        if (!input || !input.dataset || !input.dataset.category) {
            return;
        }
        var wanted = input.checked;
        input.disabled = true;
        setStatus("Saving\u2026");
        request("POST", { category: input.dataset.category, enabled: wanted }).then(function (state) {
            render(state);
            setStatus("Saved.");
        }).catch(function () {
            input.checked = !wanted;
            input.disabled = false;
            setStatus("Could not save that change. Please try again.");
        });
    });
})();
