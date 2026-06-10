// search-filters.js — UC-1 search page wiring.
//
// Responsibilities:
//   1. Chip click → toggle the matching ?<type>=<value> query param and
//      reload. Server-side renders the next page with the chip already
//      highlighted so we don't need optimistic UI here.
//   2. Sort dropdown → tiny menu rendered absolutely under the toggle
//      button; option click rewrites ?sort=<value> and reloads.
//   3. Timeslot grid → onChange callback syncs the selected cells into
//      the hidden ``selected_slots`` form input plus a live count next
//      to the 清空 button.
//   4. 清空 button → resets the grid via TimeSlotGrid.setSelected([])
//      and clears the hidden input.
//
// The form's submit button still works as before: when the user types in
// ?q= and hits 搜尋 the form ships the current hidden-input values along
// with the query, preserving filters across the keyword query.

(function () {
  function getInputElement(id) {
    return document.getElementById(id);
  }

  function buildSlotsString(selected) {
    // ``selected`` is the TimeSlotGrid shape: [{d: 0, p: ['1','3']}, ...]
    // Backend expects comma-separated "day_period" pairs.
    var parts = [];
    (selected || []).forEach(function (entry) {
      (entry.p || []).forEach(function (p) {
        parts.push(entry.d + '_' + p);
      });
    });
    return parts.join(',');
  }

  function parseSelectedSlotsStr(str) {
    // Reverse of ``buildSlotsString``: "0_3,1_A" → [{d:0,p:['3']},{d:1,p:['A']}]
    if (!str) return [];
    var byDay = {};
    str.split(',').forEach(function (pair) {
      if (pair.indexOf('_') < 0) return;
      var seg = pair.split('_');
      var d = parseInt(seg[0], 10);
      var p = (seg[1] || '').trim();
      if (Number.isNaN(d) || !p) return;
      if (!byDay[d]) byDay[d] = [];
      byDay[d].push(p);
    });
    return Object.keys(byDay).map(function (d) {
      return { d: parseInt(d, 10), p: byDay[d] };
    });
  }

  function updateSlotCount(count) {
    var label = document.getElementById('tsg-count');
    if (!label) return;
    label.textContent = count > 0 ? '· 已選 ' + count + ' 節' : '';
  }

  function syncSelectedSlots(selected) {
    var input = getInputElement('selected_slots_input');
    if (!input) return;
    var str = buildSlotsString(selected);
    input.value = str;
    var count = str ? str.split(',').length : 0;
    updateSlotCount(count);
  }

  function applyLiveFormState(url) {
    // Chip / sort navigation rebuilds the URL from window.location, but
    // the keyword box and the dragged grid cells only reach the server
    // on form submit — without this merge a chip toggle would silently
    // drop whatever the user typed or dragged since the last load.
    // ``searchParams.set`` both URL-encodes and replaces any existing
    // value, so no duplicate params are produced.
    var qInput = document.getElementById('search-q-input');
    if (qInput) {
      var q = qInput.value.trim();
      if (q) {
        url.searchParams.set('q', q);
      } else {
        url.searchParams.delete('q');
      }
    }
    var slotsInput = getInputElement('selected_slots_input');
    if (slotsInput) {
      if (slotsInput.value) {
        url.searchParams.set('selected_slots', slotsInput.value);
      } else {
        url.searchParams.delete('selected_slots');
      }
    }
  }

  function reloadWithParam(key, value) {
    var url = new URL(window.location.href);
    var current = url.searchParams.get(key);
    if (value === null) {
      url.searchParams.delete(key);
    } else if (current === String(value)) {
      url.searchParams.delete(key);
    } else {
      url.searchParams.set(key, value);
    }
    applyLiveFormState(url);
    // Always reset the paginator when filters change so the user lands
    // on page 1 of the new result set, not an empty out-of-range page.
    url.searchParams.delete('page');
    window.location.href = url.toString();
  }

  function wireChipClicks() {
    document.querySelectorAll('.chip[data-filter-type]').forEach(function (chip) {
      chip.style.cursor = 'pointer';
      chip.addEventListener('click', function () {
        var type = chip.dataset.filterType;
        var value = chip.dataset.filterValue;
        if (!type) return;
        // 'rating' / 'aplus' / 'workload' all map to a single hidden
        // input each — toggle ?<type>=<value> as the contract.
        var paramKey = ({
          rating: 'min_rating',
          aplus: 'min_a_plus_pct',
          workload: 'max_workload',
        })[type] || type;
        reloadWithParam(paramKey, value);
      });
      chip.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          chip.click();
        }
      });
    });
  }

  function wireSortDropdown() {
    var toggle = document.getElementById('sort-toggle');
    var menu = document.getElementById('sort-menu');
    if (!toggle || !menu) return;

    toggle.addEventListener('click', function (e) {
      e.stopPropagation();
      var hidden = menu.classList.contains('hidden');
      menu.classList.toggle('hidden');
      toggle.setAttribute('aria-expanded', hidden ? 'true' : 'false');
      if (hidden) {
        // Just opened — move focus into the listbox so keyboard users
        // can Tab/Enter through the options.
        var first = menu.querySelector('[data-sort-value]');
        if (first) first.focus();
      }
    });

    menu.querySelectorAll('[data-sort-value]').forEach(function (opt) {
      opt.addEventListener('click', function (e) {
        e.stopPropagation();
        var value = opt.dataset.sortValue;
        if (!value) return;
        var url = new URL(window.location.href);
        url.searchParams.set('sort', value);
        applyLiveFormState(url);
        url.searchParams.delete('page');
        window.location.href = url.toString();
      });
      opt.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          opt.click();
        }
      });
    });

    // Click outside closes the menu.
    document.addEventListener('click', function (e) {
      if (!menu.classList.contains('hidden') &&
          !menu.contains(e.target) &&
          e.target !== toggle) {
        menu.classList.add('hidden');
        toggle.setAttribute('aria-expanded', 'false');
      }
    });

    // Escape closes the menu and returns focus to the toggle.
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !menu.classList.contains('hidden')) {
        menu.classList.add('hidden');
        toggle.setAttribute('aria-expanded', 'false');
        toggle.focus();
      }
    });
  }

  function wireClearGrid(grid) {
    var btn = document.getElementById('clear-tsg-btn');
    if (!btn) return;
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      if (grid && typeof grid.setSelected === 'function') {
        grid.setSelected([]);
      }
      var input = getInputElement('selected_slots_input');
      if (input) input.value = '';
      updateSlotCount(0);
    });
  }

  function init(opts) {
    opts = opts || {};
    // Seed the count label with whatever the server-side rendered hidden
    // input value already says (preserved after a paginate).
    var initial = getInputElement('selected_slots_input');
    if (initial && initial.value) {
      updateSlotCount(initial.value.split(',').filter(Boolean).length);
    }
    wireChipClicks();
    wireSortDropdown();
    wireClearGrid(opts.grid);
  }

  window.SearchFilters = {
    init: init,
    syncSelectedSlots: syncSelectedSlots,
    parseSelectedSlotsStr: parseSelectedSlotsStr,
    buildSlotsString: buildSlotsString,
  };
})();
