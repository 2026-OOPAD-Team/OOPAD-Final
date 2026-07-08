// TimeSlot Grid — vanilla JS reusable component
// Usage:
//   window.TimeSlotGrid({
//     mount: HTMLElement,
//     selected: [{d:0, p:[1,2]}],          // user's filter selection (clickable, drag-selectable)
//     existing: [{d:1, p:[2,3], label:'資料結構'}],   // already-enrolled (orange, right-click to remove)
//     conflicts: [{d:1, p:[3], label:'與X衝堂'}],     // red overlay
//     readonly: false,                      // disables editing
//     onChange: (selected) => {},
//   })
// Returns { setSelected, setExisting, setConflicts, getSelected, clearAll }.
// Touch devices: long-press a selected cell clears it (right-click
// equivalent); clearAll() backs a visible button where Shift+right-click
// is unavailable.

(function () {
  const DAYS = ['一', '二', '三', '四', '五'];
  const PERIODS = ['1','2','3','4','5','6','7','8','9','10','A','B','C','D','E'];
  const TIME = {
    '1':'08:10','2':'09:10','3':'10:20','4':'11:20','5':'12:20',
    '6':'13:20','7':'14:20','8':'15:30','9':'16:30','10':'17:30',
    'A':'18:25','B':'19:20','C':'20:15','D':'21:10','E':'22:05'
  };

  function key(d, p) { return d + ':' + p; }

  // Course labels are untrusted (a course name could contain markup),
  // so escape them before interpolating into innerHTML. Prevents stored
  // XSS via a crafted course/review title bleeding into the grid.
  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function expandSlots(slots) {
    const set = new Set();
    const meta = {};
    (slots || []).forEach(s => {
      // Tolerate callers that pass a single period instead of an
      // array. Without this guard, a stray ``{d:1, p:"3"}`` makes
      // ``s.p.forEach`` throw and aborts any inline init that runs
      // after the grid is constructed (search page chip wiring).
      const periods = Array.isArray(s.p) ? s.p : [s.p];
      periods.forEach(p => {
        const k = key(s.d, p);
        set.add(k);
        if (s.label) meta[k] = s.label;
      });
    });
    return { set, meta };
  }

  window.TimeSlotGrid = function (opts) {
    const mount = opts.mount;
    if (!mount) return;
    const state = {
      selected: opts.selected ? [...opts.selected] : [],
      existing: opts.existing || [],
      conflicts: opts.conflicts || [],
      readonly: !!opts.readonly,
      compact: !!opts.compact,
      cellH: opts.cellH || 32,
      cellW: opts.cellW || null,
    };

    // Long-press bookkeeping lives at instance level (not inside
    // attachEvents) because a long-press clear re-renders the grid:
    // the synthetic contextmenu/click the browser fires afterwards may
    // land on the NEW grid element, whose handlers must still know a
    // long-press just happened so they can swallow those events.
    const LONG_PRESS_MS = 600;
    let longPressTimer = null;
    let longPressFired = false;

    function getSelectedSet() {
      const set = new Set();
      state.selected.forEach(s => s.p.forEach(p => set.add(key(s.d, p))));
      return set;
    }

    function setFromSet(set) {
      // group by day
      const byDay = {};
      set.forEach(k => {
        const [d, p] = k.split(':');
        (byDay[d] ||= []).push(p);
      });
      state.selected = Object.entries(byDay).map(([d, ps]) => ({ d: +d, p: ps }));
      if (opts.onChange) opts.onChange(state.selected);
    }

    // Clears every selected cell. Shared by Shift+right-click and the
    // public API so templates can wire a touch-friendly button to it.
    function clearAll() {
      setFromSet(new Set());
      render();
    }

    function render() {
      const existing = expandSlots(state.existing);
      const conflicts = expandSlots(state.conflicts);
      const selectedSet = getSelectedSet();

      const cellH = state.cellH;
      const cellW = state.cellW;

      const grid = document.createElement('div');
      grid.className = 'tsg';
      grid.style.gridTemplateColumns = `36px repeat(5, ${cellW ? cellW + 'px' : '1fr'})`;
      grid.style.gridAutoRows = `${cellH}px`;

      // header row
      const corner = document.createElement('div');
      corner.className = 'tsg-cell tsg-cell-header';
      grid.appendChild(corner);
      DAYS.forEach((d, di) => {
        const c = document.createElement('div');
        c.className = 'tsg-cell tsg-cell-header';
        c.dataset.state = 'header';
        c.textContent = '週' + d;
        grid.appendChild(c);
      });

      // body
      PERIODS.forEach((p, pi) => {
        const head = document.createElement('div');
        head.className = 'tsg-cell tsg-cell-rowhead';
        head.dataset.state = 'header';
        head.innerHTML = `<div class="text-center leading-tight"><div>${p}</div>${state.compact?'':`<div style="font-size:9px;font-weight:400;opacity:.7">${TIME[p]}</div>`}</div>`;
        grid.appendChild(head);

        DAYS.forEach((_, di) => {
          const c = document.createElement('div');
          c.className = 'tsg-cell';
          c.dataset.d = di;
          c.dataset.p = p;
          const k = key(di, p);
          if (existing.set.has(k)) {
            c.dataset.state = 'existing';
            const lbl = existing.meta[k];
            if (lbl) c.innerHTML = `<span class="tsg-cell-label">${escapeHtml(lbl)}</span>`;
          } else if (conflicts.set.has(k)) {
            c.dataset.state = 'conflict';
            const lbl = conflicts.meta[k];
            if (lbl) c.innerHTML = `<span class="tsg-cell-label" style="color:var(--danger-600)">${escapeHtml(lbl)}</span>` +
              `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" class="tsg-cell-conflict-x"><path stroke-linecap="round" d="M6 18L18 6M6 6l12 12"/></svg>`;
          } else if (selectedSet.has(k)) {
            c.dataset.state = 'selected';
          } else {
            c.dataset.state = 'empty';
          }
          if (!state.readonly && c.dataset.state !== 'existing') {
            // Keyboard path: Tab to a cell, Enter/Space toggles it.
            // Drag-range selection stays mouse-only.
            c.tabIndex = 0;
            c.setAttribute('role', 'button');
            c.setAttribute(
              'aria-label',
              '週' + DAYS[di] + ' 第 ' + p + ' 節' +
                (c.dataset.state === 'selected' ? '（已選）' : ''),
            );
          }
          grid.appendChild(c);
        });
      });

      mount.innerHTML = '';
      mount.appendChild(grid);
      attachEvents(grid, selectedSet, existing.set);
    }

    function attachEvents(grid, selectedSet, existingSet) {
      if (state.readonly) return;
      let dragging = false;
      let dragMode = null; // 'add' | 'remove'
      let preview = new Set();

      function cellsBetween(a, b) {
        const d1 = +a.dataset.d, d2 = +b.dataset.d;
        const p1 = PERIODS.indexOf(a.dataset.p), p2 = PERIODS.indexOf(b.dataset.p);
        const dmin = Math.min(d1,d2), dmax = Math.max(d1,d2);
        const pmin = Math.min(p1,p2), pmax = Math.max(p1,p2);
        const out = [];
        for (let d = dmin; d <= dmax; d++) {
          for (let p = pmin; p <= pmax; p++) out.push(key(d, PERIODS[p]));
        }
        return out;
      }

      function getCellAt(x, y) {
        const el = document.elementFromPoint(x, y);
        if (!el) return null;
        const cell = el.closest('.tsg-cell');
        if (!cell || !cell.dataset.d) return null;
        return cell;
      }

      function clearPreview() {
        preview.forEach(k => {
          const [d,p] = k.split(':');
          const cell = grid.querySelector(`.tsg-cell[data-d="${d}"][data-p="${p}"]`);
          if (cell && cell.dataset.state === 'preview') {
            cell.dataset.state = selectedSet.has(k) ? 'selected' : 'empty';
          }
        });
        preview = new Set();
      }

      grid.addEventListener('mousedown', (e) => {
        if (e.button === 2) return; // right click handled separately
        // Ignore the synthetic mousedown some browsers emit right
        // after a long-press clear — it would re-select the cell.
        if (longPressFired) { e.preventDefault(); return; }
        const cell = e.target.closest('.tsg-cell');
        if (!cell || !cell.dataset.d) return;
        if (cell.dataset.state === 'existing') return;
        e.preventDefault();
        dragging = true;
        const k = key(+cell.dataset.d, cell.dataset.p);
        dragMode = selectedSet.has(k) ? 'remove' : 'add';
        preview = new Set([k]);
        if (dragMode === 'add') cell.dataset.state = 'preview';
        else cell.dataset.state = 'empty';
        window.__tsgAnchor = cell;
      });

      grid.addEventListener('mousemove', (e) => {
        if (!dragging) return;
        const cell = getCellAt(e.clientX, e.clientY);
        if (!cell) return;
        const anchor = window.__tsgAnchor;
        clearPreview();
        const cells = cellsBetween(anchor, cell);
        cells.forEach(k => {
          const [d,p] = k.split(':');
          const c = grid.querySelector(`.tsg-cell[data-d="${d}"][data-p="${p}"]`);
          if (!c) return;
          if (c.dataset.state === 'existing') return;
          if (dragMode === 'add') {
            preview.add(k);
            if (!selectedSet.has(k)) c.dataset.state = 'preview';
          } else {
            preview.add(k);
            c.dataset.state = 'empty';
          }
        });
      });

      window.addEventListener('mouseup', (e) => {
        if (!dragging) return;
        dragging = false;
        // commit
        preview.forEach(k => {
          if (dragMode === 'add') selectedSet.add(k);
          else selectedSet.delete(k);
        });
        preview = new Set();
        setFromSet(selectedSet);
        render();
      });

      // right-click clear / remove existing
      grid.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        // A long-press on mobile fires a synthetic contextmenu; the
        // cell is already cleared, so swallow it here.
        if (longPressFired) return;
        // Android Chrome fires the native contextmenu at ~500ms, before
        // our own long-press timer. Adopt the in-flight press: cancel
        // the timer (no redundant second clear) and arm the ghost-click
        // guards, then fall through to the single-clear below.
        if (longPressTimer) {
          clearTimeout(longPressTimer);
          longPressTimer = null;
          longPressFired = true;
        }
        const cell = e.target.closest('.tsg-cell');
        if (!cell || !cell.dataset.d) return;
        const k = key(+cell.dataset.d, cell.dataset.p);
        // shift+right click clears all selections
        if (e.shiftKey) {
          clearAll();
          return;
        }
        if (selectedSet.has(k)) {
          selectedSet.delete(k);
          setFromSet(selectedSet);
          render();
        }
      });

      // --- touch support ---
      // Right-click is unreachable on touch devices, so a long-press
      // (~600ms hold without moving) on a selected cell clears that
      // single cell — same path as the contextmenu single-clear above.
      // Quick taps keep flowing through the synthetic mouse events the
      // browser already emits, so plain tap-to-toggle is unaffected.
      grid.addEventListener('touchstart', (e) => {
        longPressFired = false;
        if (e.touches.length !== 1) return;
        const cell = e.target.closest('.tsg-cell');
        if (!cell || !cell.dataset.d) return;
        const k = key(+cell.dataset.d, cell.dataset.p);
        if (!selectedSet.has(k)) return; // only selected cells are clearable
        longPressTimer = setTimeout(() => {
          longPressTimer = null;
          longPressFired = true;
          selectedSet.delete(k);
          setFromSet(selectedSet);
          render();
        }, LONG_PRESS_MS);
      }, { passive: true });

      // Any movement means scrolling/dragging, not a long-press.
      grid.addEventListener('touchmove', () => {
        if (longPressTimer) { clearTimeout(longPressTimer); longPressTimer = null; }
      }, { passive: true });

      ['touchend', 'touchcancel'].forEach((type) => {
        grid.addEventListener(type, (e) => {
          if (longPressTimer) { clearTimeout(longPressTimer); longPressTimer = null; }
          if (longPressFired) {
            // Block the synthetic mousedown/mouseup/click this touch
            // would otherwise produce — the cell is already cleared.
            if (e.cancelable) e.preventDefault();
            // Fallback reset in case no synthetic click ever arrives.
            setTimeout(() => { longPressFired = false; }, 700);
          }
        }, { passive: false });
      });

      // Capture-phase click guard: swallow the one synthetic click a
      // long-press may still leave behind, then re-arm normal clicks.
      grid.addEventListener('click', (e) => {
        if (longPressFired) {
          e.preventDefault();
          e.stopPropagation();
          longPressFired = false;
        }
      }, true);

      // keyboard toggle: Enter / Space flips a single cell, mirroring
      // the single-cell mousedown→mouseup path.
      grid.addEventListener('keydown', (e) => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        const cell = e.target.closest('.tsg-cell');
        if (!cell || !cell.dataset.d) return;
        if (cell.dataset.state === 'existing') return;
        e.preventDefault();
        const k = key(+cell.dataset.d, cell.dataset.p);
        if (selectedSet.has(k)) selectedSet.delete(k);
        else selectedSet.add(k);
        setFromSet(selectedSet);
        render();
        // Re-focus the same cell after the re-render so Tab position
        // isn't lost.
        const again = mount.querySelector(
          `.tsg-cell[data-d="${cell.dataset.d}"][data-p="${cell.dataset.p}"]`,
        );
        if (again) again.focus();
      });

      // tooltips on hover for existing/conflict
      grid.querySelectorAll('.tsg-cell[data-state="existing"], .tsg-cell[data-state="conflict"]').forEach(c => {
        c.title = c.querySelector('.tsg-cell-label')?.textContent || '';
      });
    }

    render();
    return {
      setSelected: (sel) => { state.selected = sel; render(); },
      setExisting: (ex) => { state.existing = ex; render(); },
      setConflicts: (cf) => { state.conflicts = cf; render(); },
      getSelected: () => state.selected,
      // Touch-friendly clear-all (same path as Shift+right-click);
      // fires onChange like any other edit.
      clearAll: clearAll,
    };
  };
})();
