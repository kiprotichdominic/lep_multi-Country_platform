/*
 * Material-style form controls on top of Bootstrap.
 *
 * 1. Outlined fields (.app-outlined): the label sits inside the field and floats
 *    into the border when the field has focus or a value (MUI "outlined" variant).
 *    This script only keeps the .is-filled class in step with the value.
 *
 * 2. Select menus: every <select class="form-select"> (not multiple, not
 *    data-native) gets a button + listbox in MUI's style. The native select stays
 *    in the form, visually hidden, and is the single source of truth: choosing an
 *    option sets its value and fires "change", so existing listeners (auto-submit
 *    filters, the record form's country picker) keep working. Without JavaScript
 *    the native select is used as is. <optgroup>s become sticky group headers.
 *
 * 3. Search: long selects (more than SEARCH_THRESHOLD options, or any select with
 *    data-searchable) get a filter box at the top of the menu. It matches the
 *    option text, its group and its value anywhere ("nai", "africa", "buenos").
 *    data-searchable="off" opts out.
 *
 * Keyboard (WAI-ARIA select-only combobox): Enter/Space/Alt+Down open, Up/Down/
 * Home/End move, Enter/Space choose, Escape/Tab close, typing jumps to a match.
 * With a search box, typing on the closed button opens the menu and starts the
 * search; in the box, Up/Down move, Enter chooses, Escape closes.
 */
(function () {
  "use strict";

  var SEARCH_THRESHOLD = 10;

  // --- Outlined fields ---------------------------------------------------------

  function syncFilled(control) {
    if (!control.matches || !control.matches(".form-control, .form-select")) return;
    var box = control.closest(".app-outlined");
    if (!box) return;
    var filled = control.value !== "" || control.type === "date";
    box.classList.toggle("is-filled", filled);
  }

  document.querySelectorAll(".app-outlined .form-control, .app-outlined .form-select").forEach(syncFilled);
  document.addEventListener("input", function (e) { syncFilled(e.target); });
  document.addEventListener("change", function (e) { syncFilled(e.target); });

  // --- Password reveal -------------------------------------------------------------
  // Every password input gets an eye button that shows or hides what was typed.
  // Without JavaScript the field is a plain password input.

  function enhancePassword(input) {
    var wrap = document.createElement("div");
    wrap.className = "app-password";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    var button = document.createElement("button");
    button.type = "button";
    button.className = "app-password-toggle";
    button.setAttribute("aria-controls", input.id);
    var icon = document.createElement("i");
    icon.setAttribute("aria-hidden", "true");
    button.appendChild(icon);
    function show(visible) {
      input.type = visible ? "text" : "password";
      icon.className = visible ? "bi bi-eye-slash" : "bi bi-eye";
      button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
      button.setAttribute("aria-pressed", visible ? "true" : "false");
    }
    button.addEventListener("click", function () {
      show(input.type === "password");
      input.focus();
    });
    // Never submit with the password left visible (keeps it out of autofill history).
    if (input.form) input.form.addEventListener("submit", function () { show(false); });
    show(false);
    wrap.appendChild(button);
  }

  document.querySelectorAll('input[type="password"]').forEach(enhancePassword);

  // --- Select menus --------------------------------------------------------------

  var openMenu = null;
  var uid = 0;

  function enhance(select) {
    if (select.multiple || select.dataset.native !== undefined || select.dataset.enhanced) return;
    select.dataset.enhanced = "1";
    var outlined = !!select.closest(".app-outlined");
    var id = select.id || "app-select-" + (++uid);
    var listId = id + "-listbox";
    var searchable = select.dataset.searchable !== undefined
      ? select.dataset.searchable !== "off"
      : select.options.length > SEARCH_THRESHOLD;

    var wrap = document.createElement("div");
    wrap.className = "app-select";
    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(select);

    var button = document.createElement("button");
    button.type = "button";
    button.className = select.className.replace("form-select", "form-select app-select-button");
    button.id = id + "-button";
    button.setAttribute("role", "combobox");
    button.setAttribute("aria-haspopup", "listbox");
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-controls", listId);
    button.disabled = select.disabled;
    ["aria-describedby", "aria-invalid", "aria-label", "aria-required"].forEach(function (name) {
      if (select.hasAttribute(name)) button.setAttribute(name, select.getAttribute(name));
    });
    if (select.required) button.setAttribute("aria-required", "true");
    var label = select.id && document.querySelector('label[for="' + select.id + '"]');
    if (label) {
      label.id = label.id || id + "-label";
      label.htmlFor = button.id;
      button.setAttribute("aria-labelledby", label.id + " " + button.id);
    }
    var value = document.createElement("span");
    value.className = "app-select-value";
    button.appendChild(value);

    var list = document.createElement("ul");
    list.id = listId;
    list.setAttribute("role", "listbox");
    list.tabIndex = -1;
    if (label) list.setAttribute("aria-labelledby", label.id);

    // The menu is the listbox itself, or a panel holding the search box above it.
    var menu = list, search = null, status = null;
    if (searchable) {
      menu = document.createElement("div");
      menu.className = "app-select-menu has-search";
      list.className = "app-select-list";
      search = document.createElement("input");
      search.type = "search";
      search.className = "app-select-search";
      search.placeholder = "Search";
      search.autocomplete = "off";
      search.spellcheck = false;
      search.setAttribute("role", "combobox");
      search.setAttribute("aria-autocomplete", "list");
      search.setAttribute("aria-expanded", "true");
      search.setAttribute("aria-controls", listId);
      search.setAttribute("aria-label", "Search " + (label ? label.textContent.replace("*", "").trim() : "options"));
      status = document.createElement("div");
      status.className = "visually-hidden";
      status.setAttribute("role", "status");
      menu.appendChild(search);
      menu.appendChild(list);
      menu.appendChild(status);
    } else {
      list.className = "app-select-menu";
    }
    menu.hidden = true;

    wrap.insertBefore(button, select);
    wrap.appendChild(menu);
    // Hidden from everyone: the button and listbox stand in for it.
    select.classList.add("app-select-native");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");

    var active = -1; // position among the visible options
    var typed = "", typedAt = 0;
    var focusTarget = search || button; // where the keyboard lives while open

    function options() {
      return Array.prototype.filter.call(list.querySelectorAll("[role=option]"), function (item) {
        return !item.hidden;
      });
    }

    function optionItem(option) {
      var item = document.createElement("li");
      var group = option.parentNode.tagName === "OPTGROUP" ? option.parentNode.label : "";
      item.className = "app-select-option";
      item.id = listId + "-" + option.index;
      item.setAttribute("role", "option");
      item.dataset.index = option.index;
      // Type-ahead matches the option text, or "group/option" (e.g. "africa/n").
      item.dataset.search = ((group ? group + "/" : "") + option.text).toLowerCase();
      // The search box also matches the value (e.g. "buenos_aires").
      item.dataset.haystack = (group + " " + option.text + " " + option.value).toLowerCase();
      item.textContent = option.text;
      if (option.value === "") item.classList.add("is-placeholder");
      if (option.disabled) item.setAttribute("aria-disabled", "true");
      item.setAttribute("aria-selected", option.selected ? "true" : "false");
      return item;
    }

    // Options in DOM order, so the n-th [role=option] is select.options[n].
    function render() {
      list.innerHTML = "";
      Array.prototype.forEach.call(select.children, function (child, index) {
        if (child.tagName === "OPTGROUP") {
          var wrapper = document.createElement("li");
          wrapper.setAttribute("role", "presentation");
          var group = document.createElement("ul");
          group.setAttribute("role", "group");
          group.className = "app-select-group";
          var header = document.createElement("li");
          header.className = "app-select-subheader";
          header.id = listId + "-group-" + index;
          header.setAttribute("role", "presentation");
          header.textContent = child.label;
          group.setAttribute("aria-labelledby", header.id);
          group.appendChild(header);
          Array.prototype.forEach.call(child.children, function (option) {
            group.appendChild(optionItem(option));
          });
          wrapper.appendChild(group);
          list.appendChild(wrapper);
        } else if (child.tagName === "OPTION") {
          list.appendChild(optionItem(child));
        }
      });
      if (searchable) {
        var empty = document.createElement("li");
        empty.className = "app-select-empty";
        empty.setAttribute("role", "presentation");
        empty.textContent = "No matches";
        empty.hidden = true;
        list.appendChild(empty);
      }
      showValue();
    }

    // Show only options matching every word of the query; hide emptied groups.
    function filter(query) {
      var words = query.toLowerCase().split(/\s+/).filter(Boolean);
      var count = 0;
      list.querySelectorAll("[role=option]").forEach(function (item) {
        var match = words.every(function (word) { return item.dataset.haystack.indexOf(word) !== -1; });
        item.hidden = !match;
        if (match) count++;
      });
      list.querySelectorAll(".app-select-group").forEach(function (group) {
        group.parentNode.hidden = !group.querySelector("[role=option]:not([hidden])");
      });
      list.querySelector(".app-select-empty").hidden = count > 0;
      status.textContent = words.length ? count + (count === 1 ? " result" : " results") : "";
      list.querySelectorAll(".is-active").forEach(function (item) { item.classList.remove("is-active"); });
      active = -1;
      if (!count) { focusTarget.removeAttribute("aria-activedescendant"); return; }
      // Keep the current choice highlighted if it survived, else the first match.
      var items = options();
      var current = items.findIndex(function (item) { return item.dataset.index == select.selectedIndex; });
      list.scrollTop = 0;
      setActive(words.length || current < 0 ? 0 : current);
    }

    function showValue() {
      var option = select.options[select.selectedIndex];
      var text = "";
      // Outlined fields show the floating label instead of an empty choice.
      if (option && !(outlined && option.value === "")) {
        var group = option.parentNode.tagName === "OPTGROUP" ? option.parentNode.label : "";
        text = group ? group + " / " + option.text : option.text;
      }
      value.textContent = text;
      if (!text) value.innerHTML = "&#8203;"; // keep the line height
      list.querySelectorAll("[role=option]").forEach(function (item) {
        item.setAttribute("aria-selected", item.dataset.index == select.selectedIndex ? "true" : "false");
      });
    }

    function setActive(position) {
      var items = options();
      if (!items.length) return;
      position = Math.max(0, Math.min(items.length - 1, position));
      list.querySelectorAll(".is-active").forEach(function (item) { item.classList.remove("is-active"); });
      active = position;
      var item = items[active];
      item.classList.add("is-active");
      focusTarget.setAttribute("aria-activedescendant", item.id);
      // Keep it in view, below a sticky group header if there is one.
      var top = item.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
      var header = item.parentNode.querySelector(".app-select-subheader");
      var offset = header ? header.offsetHeight : 0;
      if (top - offset < list.scrollTop) list.scrollTop = top - offset - 8;
      else if (top + item.offsetHeight > list.scrollTop + list.clientHeight)
        list.scrollTop = top + item.offsetHeight - list.clientHeight + 8;
    }

    function open(query) {
      if (button.disabled || !menu.hidden) return;
      if (openMenu) openMenu.close(false);
      render();
      menu.hidden = false;
      wrap.classList.add("is-open");
      button.setAttribute("aria-expanded", "true");
      // Open upwards when there is no room below.
      var below = window.innerHeight - button.getBoundingClientRect().bottom;
      wrap.classList.toggle("drop-up", below < Math.min(menu.offsetHeight, 360) + 16 &&
        button.getBoundingClientRect().top > below);
      openMenu = api;
      if (search) {
        search.value = query || "";
        search.focus();
        filter(search.value);
      } else {
        var items = options();
        var current = items.findIndex(function (item) { return item.dataset.index == select.selectedIndex; });
        setActive(current < 0 ? 0 : current);
      }
    }

    function close(focus) {
      if (menu.hidden) return;
      menu.hidden = true;
      wrap.classList.remove("is-open", "drop-up");
      button.setAttribute("aria-expanded", "false");
      focusTarget.removeAttribute("aria-activedescendant");
      if (openMenu === api) openMenu = null;
      if (focus !== false) button.focus();
    }

    function chooseItem(item) {
      if (!item) return;
      var index = Number(item.dataset.index);
      var option = select.options[index];
      if (!option || option.disabled) return;
      var changed = select.selectedIndex !== index;
      select.selectedIndex = index;
      showValue();
      close();
      if (changed) select.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function chooseActive() { chooseItem(options()[active]); }

    function typeahead(key) {
      var now = Date.now();
      typed = (now - typedAt > 700 ? "" : typed) + key.toLowerCase();
      typedAt = now;
      var items = options();
      var start = typed.length === 1 ? active + 1 : active;
      for (var i = 0; i < items.length; i++) {
        var position = (start + i) % items.length;
        var item = items[position];
        if (item.textContent.toLowerCase().indexOf(typed) === 0 || item.dataset.search.indexOf(typed) === 0) {
          if (menu.hidden) chooseItem(item); // closed: select directly
          else setActive(position);
          return;
        }
      }
    }

    // Up/Down/Home/End/Page keys shared by the button and the search box.
    function move(e, inText) {
      switch (e.key) {
        case "ArrowDown": e.preventDefault(); setActive(active + 1); return true;
        case "ArrowUp": e.preventDefault(); setActive(active - 1); return true;
        case "PageDown": e.preventDefault(); setActive(active + 8); return true;
        case "PageUp": e.preventDefault(); setActive(active - 8); return true;
        case "Home": if (inText) return false; e.preventDefault(); setActive(0); return true;
        case "End": if (inText) return false; e.preventDefault(); setActive(options().length - 1); return true;
      }
      return false;
    }

    button.addEventListener("click", function () { menu.hidden ? open() : close(); });
    button.addEventListener("keydown", function (e) {
      var isOpen = !menu.hidden;
      if (isOpen && move(e, false)) return;
      switch (e.key) {
        case "ArrowDown":
        case "ArrowUp":
          e.preventDefault();
          open();
          break;
        case "Enter":
        case " ":
          if (e.key === " " && typed && Date.now() - typedAt < 700) { e.preventDefault(); typeahead(" "); break; }
          e.preventDefault();
          isOpen ? chooseActive() : open();
          break;
        case "Escape": if (isOpen) { e.preventDefault(); close(); } break;
        case "Tab": if (isOpen) { chooseActive(); } break;
        default:
          if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
            if (search) { e.preventDefault(); open(e.key); } // start searching
            else typeahead(e.key);
          }
      }
    });

    if (search) {
      search.addEventListener("input", function () { filter(search.value); });
      search.addEventListener("keydown", function (e) {
        if (move(e, true)) return;
        switch (e.key) {
          case "Enter": e.preventDefault(); chooseActive(); break; // never submits the form
          case "Escape":
            e.preventDefault();
            e.stopPropagation(); // don't also close a surrounding modal
            close();
            break;
          case "Tab": close(false); break; // leave without changing the value
        }
      });
    }

    list.addEventListener("mousedown", function (e) { e.preventDefault(); }); // keep focus where it is
    list.addEventListener("click", function (e) {
      chooseItem(e.target.closest(".app-select-option"));
    });
    list.addEventListener("mousemove", function (e) {
      var item = e.target.closest(".app-select-option");
      var items = options();
      if (item && items[active] !== item) setActive(items.indexOf(item));
    });
    // Programmatic changes to the native select (e.g. form reset) show up too.
    select.addEventListener("change", showValue);
    select.form && select.form.addEventListener("reset", function () { setTimeout(showValue); });

    var api = { close: close, wrap: wrap };
    render();
  }

  document.addEventListener("mousedown", function (e) {
    if (openMenu && !openMenu.wrap.contains(e.target)) openMenu.close(false);
  });
  window.addEventListener("resize", function () { if (openMenu) openMenu.close(false); });

  function enhanceAll(root) {
    (root || document).querySelectorAll("select.form-select").forEach(enhance);
  }
  enhanceAll();
  // Rows added later (e.g. "+ Add district") can call this.
  window.appEnhanceSelects = enhanceAll;

  // --- Date pickers ----------------------------------------------------------------
  // <input type="date"> gets a flatpickr calendar in the app's colours. The original
  // input keeps the ISO value (YYYY-MM-DD) the form posts; a text input shows
  // "6 Dec 2026". Its min/max attributes become the selectable range. Without
  // flatpickr (or on phones, where flatpickr defers to it) the native picker is used.
  function enhanceDate(input) {
    if (!window.flatpickr || input.dataset.enhanced) return;
    input.dataset.enhanced = "1";
    function setPicking(on) {
      var box = input.closest(".app-outlined");
      if (box) box.classList.toggle("is-picking", on);
    }
    var picker = window.flatpickr(input, {
      altInput: true,
      altFormat: "j M Y",
      dateFormat: "Y-m-d",
      allowInput: true,
      minDate: input.min || null,
      maxDate: input.max || null,
      monthSelectorType: "static",
      prevArrow: '<i class="bi bi-chevron-left" aria-hidden="true"></i>',
      nextArrow: '<i class="bi bi-chevron-right" aria-hidden="true"></i>',
      onReady: function (_, __, fp) { addYearMonthViews(fp); },
      // Focus moves into the calendar's buttons; keep the field looking active.
      onOpen: function () { setPicking(true); },
      onChange: function () { syncFilled(picker.altInput || input); },
      onClose: function (_, __, fp) {
        setPicking(false);
        syncFilled(picker.altInput || input);
        if (fp.appShowView) fp.appShowView("days");
      },
      onMonthChange: function (_, __, fp) { if (fp.appUpdateTitle) fp.appUpdateTitle(); },
      onYearChange: function (_, __, fp) { if (fp.appUpdateTitle) fp.appUpdateTitle(); },
    });
    var alt = picker.altInput;
    if (!alt) return; // native mobile input
    alt.classList.add("app-date-input");
    alt.placeholder = "Choose a date";
    alt.id = input.id + "-display";
    ["aria-describedby", "aria-invalid", "aria-required"].forEach(function (name) {
      if (input.hasAttribute(name)) alt.setAttribute(name, input.getAttribute(name));
    });
    var label = input.id && document.querySelector('label[for="' + input.id + '"]');
    if (label) label.htmlFor = alt.id;
    syncFilled(alt);
  }

  // The "November 2008" title is a button that drills up: days -> months -> years.
  // Picking a year shows its months; picking a month goes back to its days. Years
  // and months outside min/max are disabled, so far-back dates (a date of birth)
  // take three clicks instead of scrolling month by month.
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var YEARS_PER_PAGE = 12;

  function addYearMonthViews(fp) {
    var cal = fp.calendarContainer;
    var current = cal.querySelector(".flatpickr-current-month");
    var view = "days";
    var shownYear; // year on the months view; first year on the years view

    var title = document.createElement("button");
    title.type = "button";
    title.className = "app-dp-title";
    current.appendChild(title);

    var panel = document.createElement("div");
    panel.className = "app-dp-panel";
    panel.hidden = true;
    panel.innerHTML =
      '<div class="app-dp-head">' +
      '<button type="button" class="app-dp-nav" data-step="-1"><i class="bi bi-chevron-left" aria-hidden="true"></i></button>' +
      '<button type="button" class="app-dp-title" data-up></button>' +
      '<button type="button" class="app-dp-nav" data-step="1"><i class="bi bi-chevron-right" aria-hidden="true"></i></button>' +
      '</div><div class="app-dp-grid" role="grid"></div>';
    cal.appendChild(panel);
    var panelTitle = panel.querySelector("[data-up]");
    var grid = panel.querySelector(".app-dp-grid");
    var prev = panel.querySelector('[data-step="-1"]');
    var next = panel.querySelector('[data-step="1"]');

    function bound(name) { var d = fp.config[name]; return d ? { y: d.getFullYear(), m: d.getMonth() } : null; }
    function selected() { var d = fp.selectedDates[0]; return d ? { y: d.getFullYear(), m: d.getMonth() } : null; }
    function monthOutOfRange(y, m) {
      var min = bound("minDate"), max = bound("maxDate");
      return (min && (y < min.y || (y === min.y && m < min.m))) || (max && (y > max.y || (y === max.y && m > max.m)));
    }
    function yearOutOfRange(y) {
      var min = bound("minDate"), max = bound("maxDate");
      return (min && y < min.y) || (max && y > max.y);
    }

    function updateTitle() {
      title.innerHTML = fp.l10n.months.longhand[fp.currentMonth] + " " + fp.currentYear +
        ' <i class="bi bi-chevron-down" aria-hidden="true"></i>';
      title.setAttribute("aria-label", "Choose month and year, currently " + title.textContent.trim());
    }

    function cell(text, value, disabled, isSelected, isToday) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "app-dp-cell" + (isSelected ? " is-selected" : "") + (isToday ? " is-today" : "");
      b.textContent = text;
      b.dataset.value = value;
      b.disabled = !!disabled;
      if (isSelected) b.setAttribute("aria-pressed", "true");
      return b;
    }

    function render() {
      var today = new Date(), sel = selected();
      grid.innerHTML = "";
      if (view === "years") {
        var last = shownYear + YEARS_PER_PAGE - 1;
        panelTitle.textContent = shownYear + " \u2013 " + last;
        panelTitle.disabled = true;
        for (var y = shownYear; y <= last; y++) {
          grid.appendChild(cell(y, y, yearOutOfRange(y), sel && sel.y === y, today.getFullYear() === y));
        }
        prev.disabled = yearOutOfRange(shownYear - 1);
        next.disabled = yearOutOfRange(last + 1);
        prev.setAttribute("aria-label", "Earlier years");
        next.setAttribute("aria-label", "Later years");
      } else {
        panelTitle.innerHTML = shownYear + ' <i class="bi bi-chevron-down" aria-hidden="true"></i>';
        panelTitle.disabled = false;
        panelTitle.setAttribute("aria-label", "Choose year, currently " + shownYear);
        MONTHS.forEach(function (name, m) {
          grid.appendChild(cell(name, m, monthOutOfRange(shownYear, m),
            sel && sel.y === shownYear && sel.m === m,
            today.getFullYear() === shownYear && today.getMonth() === m));
        });
        prev.disabled = yearOutOfRange(shownYear - 1);
        next.disabled = yearOutOfRange(shownYear + 1);
        prev.setAttribute("aria-label", "Previous year");
        next.setAttribute("aria-label", "Next year");
      }
      var focus = grid.querySelector(".is-selected:not(:disabled)") || grid.querySelector(".is-today:not(:disabled)") ||
        grid.querySelector(".app-dp-cell:not(:disabled)");
      if (focus) focus.focus({ preventScroll: true });
    }

    function showView(name, year) {
      view = name;
      cal.classList.toggle("app-dp-drilled", name !== "days");
      panel.hidden = name === "days";
      if (name === "days") { updateTitle(); return; }
      year = year != null ? year : fp.currentYear;
      shownYear = name === "years" ? year - (((year % YEARS_PER_PAGE) + YEARS_PER_PAGE) % YEARS_PER_PAGE) : year;
      render();
    }

    title.addEventListener("click", function () { showView("months"); });
    panelTitle.addEventListener("click", function () { if (view === "months") showView("years", shownYear); });
    prev.addEventListener("click", function () { shownYear -= view === "years" ? YEARS_PER_PAGE : 1; render(); });
    next.addEventListener("click", function () { shownYear += view === "years" ? YEARS_PER_PAGE : 1; render(); });
    grid.addEventListener("click", function (e) {
      var b = e.target.closest(".app-dp-cell");
      if (!b || b.disabled) return;
      var value = Number(b.dataset.value);
      if (view === "years") { showView("months", value); return; }
      fp.changeYear(shownYear);
      fp.changeMonth(value, false);
      showView("days");
    });
    // Escape steps back to the days instead of closing the whole calendar.
    panel.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      showView("days");
      title.focus();
    });

    fp.appUpdateTitle = updateTitle;
    fp.appShowView = showView;
    updateTitle();
  }

  document.querySelectorAll('input[type="date"]').forEach(enhanceDate);
})();
