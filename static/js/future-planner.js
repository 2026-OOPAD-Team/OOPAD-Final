// UC-9 future planner.
// ---------------------
// Hydrates the canvas from <script id="planner-payload">, lets the
// student drag recommendation chips into editable semester columns,
// debounces an autosave to /planner/future/save/, and surfaces
// prerequisite violations as red borders on offending course chips.
// A debounced catalog search (/planner/future/search/) feeds extra
// courses into the tray so the plan is not limited to the 8
// curriculum-derived recommendations.
//
// State shape (kept in memory only):
//
//   {
//     semesters: string[],
//     plan: { "0": [ {code,name,credits,prereqs}, ... ], ... },
//     editable: Set<string>,
//     recommendations: [ {code,name,credits,category,reason,prereqs}, ... ],
//   }
//
// Past / current semester columns and prediction chips already placed
// somewhere on the canvas are stripped from the tray server-side.

(function () {
  'use strict';

  const payloadEl = document.getElementById('planner-payload');
  let payload = {};
  try {
    payload = JSON.parse(payloadEl ? payloadEl.textContent : '{}');
  } catch (e) {
    console.error('UC-9: invalid planner payload', e);
    payload = {};
  }

  const SEMESTERS = payload.semesters || [
    '大一上', '大一下', '大二上', '大二下',
    '大三上', '大三下', '大四上', '大四下',
  ];
  const CATEGORY_CLASS = { '必修': 0, '通識': 1, '必選': 2, '選修': 3 };

  const state = {
    plan: {},
    editable: new Set(payload.editable_keys || []),
    recommendations: (payload.predictions || []).map(p => ({
      code: p.code,
      name: p.name,
      annotation: p.annotation || '',
      credits: p.credits || 0,
      category: p.category || '',
      reason: p.reason || '',
      is_required: !!p.is_required,
      prereqs: p.prereqs || [],
    })),
    saveUrl: payload.save_url || '/planner/future/save/',
    searchUrl: payload.search_url || '/planner/future/search/',
    candidateBatchAddUrl: payload.candidate_batch_add_url || '/planner/candidates/batch-add/',
    available: payload.available !== false,
    // Optimistic-concurrency token for the saved plan: the ISO
    // updated_at of the row this page rendered, or null when nothing is
    // saved yet. We hydrate ONCE and never poll, so a tab left open
    // while another one saves is holding a stale snapshot; the token is
    // what lets the server refuse that tab's write instead of letting
    // it overwrite the newer plan (see doSave / applyServerPlan).
    planVersion: payload.plan_version || null,
  };

  // Catalog search results (raw rows from /planner/future/search/).
  // Kept outside `state` because they are transient UI, not plan data.
  let searchResults = [];

  // Semester indices (as strings) with an in-flight "加入候選池" request.
  // Kept outside `state` for the same reason as `searchResults` above —
  // it is transient request bookkeeping, not persisted plan data. Read
  // by renderColumns() to disable the button and show "加入中…" for the
  // duration of the fetch.
  const pendingPoolAdd = new Set();

  // Seed plan from server snapshot. Server emits { "0": [{code,...}], ... }
  // already including past/current real enrollment + any saved future
  // entries we previously persisted, so we just clone it.
  const seedPlan = payload.current_plan || {};
  for (let i = 0; i < 8; i++) {
    state.plan[String(i)] = (seedPlan[String(i)] || []).map(c => ({
      code: c.code,
      name: c.name,
      credits: c.credits || 0,
      category: c.category || '',
      prereqs: c.prereqs || [],
    }));
  }

  // ------- helpers -----------------------------------------------------

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function isEditableSemester(idx) {
    return state.editable.has(String(idx));
  }

  function getCsrfToken() {
    // Django writes csrftoken to the cookie on first GET when {% csrf_token %}
    // is rendered (the _nav.html include guarantees that on every page).
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  function termStatus(idx) {
    if (isEditableSemester(idx)) return 'planned';
    // Anything not editable is either fully in the past or the current
    // term. We pick "current" for the last non-editable slot so the
    // badge matches what the page used to render hard-coded.
    const editableList = Array.from(state.editable).map(Number).sort((a, b) => a - b);
    const firstEditable = editableList.length ? editableList[0] : 8;
    if (idx === firstEditable - 1) return 'current';
    return 'done';
  }

  // ------- rendering ---------------------------------------------------

  function renderColumns() {
    const root = document.getElementById('terms');
    if (!root) return;
    const html = SEMESTERS.map((name, i) => {
      const idxStr = String(i);
      const courses = state.plan[idxStr] || [];
      const credits = courses.reduce((acc, c) => acc + (c.credits || 0), 0);
      const editable = isEditableSemester(i);
      const status = termStatus(i);
      const poolPending = pendingPoolAdd.has(idxStr);
      const poolLabel = poolPending
        ? '加入中…'
        : (courses.length ? `＋ 加入候選池 (${courses.length})` : '＋ 加入候選池');
      const poolDisabled = poolPending || courses.length === 0;
      const poolTitle = courses.length
        ? '把本學期規劃的課批次加入候選池'
        : '本學期尚未排課，無法加入候選池';
      const poolBtn = editable
        ? `<button type="button" class="btn btn-secondary btn-sm" data-act="add-to-pool" data-idx="${i}" ${poolDisabled ? 'disabled' : ''} title="${escapeHtml(poolTitle)}" style="width: 100%; margin-top: 4px; font-size: 11px; padding: 3px 6px;">${escapeHtml(poolLabel)}</button>`
        : '';
      const badge = status === 'done'
        ? '<span class="badge" style="background:var(--success-500); color:#fff">已修</span>'
        : status === 'current'
          ? '<span class="badge" style="background:var(--primary-700); color:#fff">本學期</span>'
          : '';

      const chipsHtml = courses.map(c => {
        const cls = CATEGORY_CLASS[c.category] !== undefined ? CATEGORY_CLASS[c.category] : 0;
        const dragAttr = editable ? 'draggable="true"' : '';
        const closeBtn = editable
          ? `<button class="absolute -top-1.5 -right-1.5 w-4 h-4 rounded-full bg-red-500 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity z-10 hover:bg-red-600 shadow-sm" style="font-size: 10px;" data-act="remove" data-code="${escapeHtml(c.code)}">✕</button>`
          : '';
        return `<div class="course-chip course-c${cls} group" ${dragAttr}
          data-anchor="${escapeHtml(c.code)}"
          data-code="${escapeHtml(c.code)}"
          data-source="plan"
          data-source-idx="${i}">
          ${closeBtn}
          <span class="font-medium hover:underline cursor-pointer" data-act="open" data-code="${escapeHtml(c.code)}" title="${escapeHtml(c.annotation || '')}">${escapeHtml(c.name)}</span>
          <span class="meta">${escapeHtml(c.code)}${!editable ? ' · 🔒' : ''}</span>
        </div>`;
      }).join('');

      const dropHint = editable
        ? '<div class="future-drop-hint" style="border: 1.5px dashed var(--border-strong); border-radius: 6px; padding: 8px; text-align: center; font-size: 11px; color: var(--text-soft); margin-top: auto;">+ 拖入課程</div>'
        : '';
      const bodyClasses = ['term-body'];
      if (status === 'done') bodyClasses.push('term-done');
      if (status === 'current') bodyClasses.push('term-current');
      const dropAttrs = editable ? 'data-drop="semester" data-idx="' + i + '"' : '';

      return `<div class="term-col">
        <div class="term-head">
          <div class="flex items-baseline justify-between">
            <p class="text-[13px] font-semibold">${escapeHtml(name)}</p>
            ${badge}
          </div>
          <p class="text-[10.5px] mt-0.5" style="color: var(--text-muted); font-family: var(--font-mono);">${courses.length} 門 · ${credits} 學分</p>
          ${poolBtn}
        </div>
        <div class="${bodyClasses.join(' ')}" ${dropAttrs}>
          ${chipsHtml}
          ${dropHint}
        </div>
      </div>`;
    }).join('');
    root.innerHTML = html;
  }

  function renderTray() {
    const tray = document.getElementById('predictions');
    if (!tray) return;
    if (!state.recommendations.length) {
      tray.innerHTML = `<div class="text-[12px]" style="color: var(--text-muted); padding: 8px;">推薦清單目前沒有額外候選課程，已全部安排在學期內。</div>`;
      return;
    }
    tray.innerHTML = state.recommendations.map(c => {
      const cls = CATEGORY_CLASS[c.category] !== undefined ? CATEGORY_CLASS[c.category] : 0;
      const reasonLine = c.reason
        ? `<span class="meta" style="color: var(--text-soft); font-size: 10px;">${escapeHtml(c.reason)}</span>`
        : '';
      return `<div class="course-chip course-c${cls} group"
        style="width: 140px; background: var(--bg-elevated); border: 1px solid var(--border);"
        draggable="true"
        data-anchor="${escapeHtml(c.code)}"
        data-code="${escapeHtml(c.code)}"
        data-source="tray">
        <span class="font-medium hover:underline cursor-pointer" data-act="open" data-code="${escapeHtml(c.code)}" title="${escapeHtml(c.annotation || '')}">${escapeHtml(c.name)}</span>
        <span class="meta">${escapeHtml(c.code)} ${c.is_required ? '· 必修' : ''}</span>
        ${reasonLine}
      </div>`;
    }).join('');
  }

  function rerender() {
    // Every rerender replaces the chip nodes wholesale, so a pending
    // tap selection would point at detached elements — drop it first.
    clearTapSelection();
    renderColumns();
    renderTray();
    renderSearchResults();
    drawLines();
  }

  // ------- catalog search -----------------------------------------------
  // The tray only ever holds up to 8 curriculum-derived chips, so the
  // search box lets the student pull ANY catalog course into the tray;
  // from there the normal drag / tap-to-move flow applies.

  let searchTimer = null;
  let searchSeq = 0;

  function knownCodes() {
    const set = new Set();
    Object.values(state.plan).forEach(list => list.forEach(c => set.add(c.code)));
    state.recommendations.forEach(c => set.add(c.code));
    return set;
  }

  function setSearchStatus(text, isError) {
    const el = document.getElementById('future-search-status');
    if (!el) return;
    el.textContent = text || '';
    el.style.color = isError ? 'var(--danger-500, #ef4444)' : 'var(--text-muted)';
  }

  function renderSearchResults() {
    const box = document.getElementById('future-search-results');
    if (!box) return;
    if (!searchResults.length) {
      box.style.display = 'none';
      box.innerHTML = '';
      return;
    }
    const placed = knownCodes();
    box.style.display = 'flex';
    box.innerHTML = searchResults.map(r => {
      const inPlan = placed.has(r.code);
      const button = inPlan
        ? '<span class="text-[11px]" style="color: var(--text-soft); white-space: nowrap;">已在計畫或托盤</span>'
        : `<button type="button" class="btn btn-secondary btn-sm" data-act="search-add" data-code="${escapeHtml(r.code)}">加入托盤</button>`;
      const teacher = r.teacher ? ` · ${escapeHtml(r.teacher)}` : '';
      return `<div class="flex items-center justify-between gap-3 px-3 py-2 rounded-lg" style="background: var(--bg-elevated); border: 1px solid var(--border);">
        <div class="min-w-0">
          <span class="font-medium text-[13px]" title="${escapeHtml(r.annotation || r.name)}">${escapeHtml(r.name)}</span>
          <span class="text-[11px]" style="color: var(--text-muted); font-family: var(--font-mono);"> ${escapeHtml(r.code)}</span>
          <div class="text-[11px]" style="color: var(--text-soft);">${escapeHtml(r.category || '')} · ${r.credits || 0} 學分${teacher}</div>
        </div>
        ${button}
      </div>`;
    }).join('');
  }

  function runSearch(q) {
    const seq = ++searchSeq;
    setSearchStatus('搜尋中…');
    fetch(`${state.searchUrl}?q=${encodeURIComponent(q)}`, { credentials: 'same-origin' })
      .then(resp => resp.json())
      .then(data => {
        if (seq !== searchSeq) return; // stale response, a newer query is out
        searchResults = (data && data.results) || [];
        renderSearchResults();
        setSearchStatus(searchResults.length ? `${searchResults.length} 筆結果` : '沒有符合的課程');
      })
      .catch(() => {
        if (seq !== searchSeq) return;
        setSearchStatus('搜尋失敗，請稍後再試', true);
      });
  }

  function onSearchInput(e) {
    const q = e.target.value.trim();
    clearTimeout(searchTimer);
    if (!q) {
      searchSeq += 1; // invalidate any in-flight response
      searchResults = [];
      renderSearchResults();
      setSearchStatus('');
      return;
    }
    searchTimer = setTimeout(() => runSearch(q), 300);
  }

  function addSearchResultToTray(code) {
    const row = searchResults.find(r => r.code === code);
    if (!row) return;
    if (knownCodes().has(code)) {
      showToast('這門課已經在計畫或托盤中', 'info');
      renderSearchResults();
      return;
    }
    state.recommendations.push({
      code: row.code,
      name: row.name,
      annotation: row.annotation || '',
      credits: row.credits || 0,
      category: row.category || '',
      reason: '搜尋加入',
      is_required: false,
      prereqs: row.prereqs || [],
    });
    rerender();
    showToast(`已將 ${row.name} 加入托盤，拖曳或點選即可排入學期`, 'ok');
  }

  // ------- drag/drop ---------------------------------------------------
  // HTML5 drag & drop covers mouse users; the tap-to-move section below
  // covers touch screens (where dragstart/drop never fire). Both paths
  // funnel into the same performMove() so state + autosave stay in sync.

  let dragState = null;

  function onDragStart(e) {
    const chip = e.target.closest('.course-chip');
    if (!chip) return;
    const source = chip.dataset.source;
    const code = chip.dataset.code;
    if (!code) return;
    if (source === 'plan') {
      const idx = chip.dataset.sourceIdx;
      if (!isEditableSemester(Number(idx))) {
        e.preventDefault();
        return;
      }
      dragState = { code, from: 'plan', fromIdx: idx };
    } else {
      dragState = { code, from: 'tray' };
    }
    // A real drag takes over: cancel any pending tap selection and flag
    // the drag so the click some browsers synthesize right after the
    // drag ends does not get misread as a tap-to-select.
    clearTapSelection();
    wasDragged = true;
    e.dataTransfer.effectAllowed = 'move';
    try { e.dataTransfer.setData('text/plain', code); } catch (_) { /* noop */ }
  }

  function onDragEnd() {
    dragState = null;
    // Re-arm tap handling on the next tick so the trailing click event
    // (if the browser emits one) still sees wasDragged === true.
    setTimeout(() => { wasDragged = false; }, 0);
  }

  function onDragOver(e) {
    if (!dragState) return;
    const dropTarget = e.target.closest('[data-drop]');
    if (!dropTarget) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
  }

  // Shared by the drop handler and the tap-to-move handler.
  // move:     {code, from: 'plan'|'tray', fromIdx?}
  // toTarget: {kind:'semester', idx} | {kind:'tray'}
  function performMove(move, toTarget) {
    if (!move) return;
    const code = move.code;

    // Pull from source.
    let course = null;
    if (move.from === 'plan') {
      const arr = state.plan[String(move.fromIdx)] || [];
      const idx = arr.findIndex(c => c.code === code);
      if (idx >= 0) {
        course = arr.splice(idx, 1)[0];
      }
    } else if (move.from === 'tray') {
      const idx = state.recommendations.findIndex(c => c.code === code);
      if (idx >= 0) {
        // Re-shape the recommendation entry to a plan entry; both
        // shapes carry code/name/credits/prereqs but the recommendation
        // has extra fields we don't persist.
        const rec = state.recommendations.splice(idx, 1)[0];
        course = {
          code: rec.code,
          name: rec.name,
          credits: rec.credits,
          category: rec.category,
          prereqs: rec.prereqs || [],
        };
      }
    }
    if (!course) return;

    // Push to destination.
    if (toTarget.kind === 'semester') {
      const destIdx = String(toTarget.idx);
      if (!isEditableSemester(toTarget.idx)) {
        // Drop on read-only column = revert.
        revertMoveSource(move, course);
      } else {
        state.plan[destIdx] = state.plan[destIdx] || [];
        // Guard against duplicate inside the same column (rare — only
        // possible if the user drags between two visible copies, which
        // server-side dedupe prevents).
        if (!state.plan[destIdx].some(c => c.code === course.code)) {
          state.plan[destIdx].push(course);
        } else {
          revertMoveSource(move, course);
        }
      }
    } else if (toTarget.kind === 'tray') {
      // Returning to the tray reconstructs a recommendation row from the
      // course bag — we lost reason / is_required on the way out but
      // both fields are decorative, so we recover them as best we can
      // from the original recommendation payload.
      const original = (payload.predictions || []).find(p => p.code === course.code);
      state.recommendations.push({
        code: course.code,
        name: course.name,
        credits: course.credits || 0,
        category: course.category || '',
        reason: original ? (original.reason || '') : '',
        is_required: original ? !!original.is_required : false,
        prereqs: course.prereqs || [],
      });
    }

    rerender();
    queueSave();
  }

  function revertMoveSource(move, course) {
    // Used when the drop target was invalid; we already spliced the
    // course out of its source, so re-insert it.
    if (move.from === 'plan') {
      const idx = String(move.fromIdx);
      state.plan[idx] = state.plan[idx] || [];
      state.plan[idx].push(course);
    } else {
      state.recommendations.push({
        code: course.code,
        name: course.name,
        credits: course.credits || 0,
        category: course.category || '',
        reason: '',
        is_required: false,
        prereqs: course.prereqs || [],
      });
    }
  }

  function onDrop(e) {
    if (!dragState) return;
    const dropTarget = e.target.closest('[data-drop]');
    if (!dropTarget) return;
    e.preventDefault();
    const move = dragState;
    dragState = null;
    const kind = dropTarget.dataset.drop;
    if (kind === 'semester') {
      performMove(move, { kind: 'semester', idx: Number(dropTarget.dataset.idx) });
    } else if (kind === 'tray') {
      performMove(move, { kind: 'tray' });
    }
    // performMove() rerenders the canvas, detaching the drag source
    // node; Chrome then fires dragend at the detached node, which never
    // bubbles up to the document-level onDragEnd. Re-arm the flag here
    // as well so a successful drop cannot leave wasDragged stuck true
    // and eat the user's next click. The synthesized post-drag click
    // (if the browser emits one) fires before this timeout runs, so
    // the guard in onClick still swallows it.
    setTimeout(() => { wasDragged = false; }, 0);
  }

  // ------- tap-to-move (touch fallback) ---------------------------------
  // HTML5 drag & drop does not fire on touch screens at all, so we offer
  // an equivalent two-tap flow: tap a course card to select it, then tap
  // a semester column (or the recommendation tray) to move it there.
  // Plain click events fire for both touch and mouse, so desktop users
  // get this as a bonus without losing drag & drop.

  let tapSelection = null; // {code, from: 'plan'|'tray', fromIdx?}
  let wasDragged = false;  // true between dragstart and just after dragend

  function clearTapSelection() {
    tapSelection = null;
    document.querySelectorAll('.course-chip.tap-selected')
      .forEach(el => el.classList.remove('tap-selected'));
    document.querySelectorAll('.tap-target')
      .forEach(el => el.classList.remove('tap-target'));
  }

  function selectChip(chip, move) {
    clearTapSelection();
    tapSelection = move;
    chip.classList.add('tap-selected');
    // Highlight every valid destination so the second tap is obvious.
    document.querySelectorAll('[data-drop="semester"]')
      .forEach(el => el.classList.add('tap-target'));
    if (move.from !== 'tray') {
      const tray = document.getElementById('predictions');
      if (tray) tray.classList.add('tap-target');
    }
  }

  function handleTap(e) {
    // 1) Tapping a movable course chip toggles / switches the selection.
    const chip = e.target.closest('.course-chip');
    if (chip && chip.dataset.code) {
      const source = chip.dataset.source;
      if (source === 'plan' && !isEditableSemester(Number(chip.dataset.sourceIdx))) {
        return; // locked (past/current) chips cannot be picked up
      }
      const sameChip = tapSelection
        && tapSelection.code === chip.dataset.code
        && tapSelection.from === source
        && (source !== 'plan' || String(tapSelection.fromIdx) === chip.dataset.sourceIdx);
      if (sameChip) {
        clearTapSelection();
        return;
      }
      selectChip(chip, source === 'plan'
        ? { code: chip.dataset.code, from: 'plan', fromIdx: chip.dataset.sourceIdx }
        : { code: chip.dataset.code, from: 'tray' });
      return;
    }

    // 2) With a chip selected, tapping a destination performs the move.
    if (!tapSelection) return;
    let dropTarget = e.target.closest('[data-drop]');
    if (!dropTarget) {
      // Be forgiving: a tap anywhere on a column (header included)
      // counts as targeting that column's drop zone.
      const col = e.target.closest('.term-col');
      if (col) dropTarget = col.querySelector('[data-drop]');
    }
    if (dropTarget) {
      const move = tapSelection;
      clearTapSelection();
      const kind = dropTarget.dataset.drop;
      if (kind === 'semester') {
        const idx = Number(dropTarget.dataset.idx);
        if (move.from === 'plan' && Number(move.fromIdx) === idx) return; // no-op
        performMove(move, { kind: 'semester', idx });
      } else if (kind === 'tray' && move.from !== 'tray') {
        performMove(move, { kind: 'tray' });
      }
      return;
    }
    // Tapping anywhere else cancels the pending selection.
    clearTapSelection();
  }

  function onKeyDown(e) {
    if (e.key === 'Escape' && tapSelection) clearTapSelection();
  }

  // ------- save (debounced) --------------------------------------------

  let saveTimer = null;
  let inflight = false;

  function planForSave() {
    // Only future semesters go up; past/current is read-only.
    const out = {};
    for (const idx of state.editable) {
      const arr = state.plan[idx] || [];
      out[idx] = arr.map(c => c.code);
    }
    return out;
  }

  function queueSave() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(doSave, 500);
  }

  function applyServerPlan(detail) {
    // Replace the editable columns with the server's copy of the plan.
    // `detail` is {"4": [{code,name,credits,prereqs}, ...], ...} — the
    // same shape the page payload's current_plan carries, so the result
    // is what a reload would have rendered. Past / current columns hold
    // real enrollment data that never lives in the saved record, so
    // they are left alone.
    if (!detail || typeof detail !== 'object') return;
    const dropped = [];
    Object.keys(detail).forEach(key => {
      const idxStr = String(key);
      if (!isEditableSemester(Number(idxStr))) return;
      // Remember what this tab had here so a chip it placed does not
      // just evaporate — anything the server does not know about goes
      // back to the tray, ready to be re-placed.
      (state.plan[idxStr] || []).forEach(c => dropped.push(c));
      state.plan[idxStr] = (detail[idxStr] || []).map(c => ({
        code: c.code,
        name: c.name,
        credits: c.credits || 0,
        category: c.category || '',
        prereqs: c.prereqs || [],
      }));
    });
    const placed = new Set();
    Object.values(state.plan).forEach(list => list.forEach(c => placed.add(c.code)));
    state.recommendations = state.recommendations.filter(c => !placed.has(c.code));
    dropped.forEach(course => {
      if (placed.has(course.code)) return;
      if (state.recommendations.some(c => c.code === course.code)) return;
      const original = (payload.predictions || []).find(p => p.code === course.code);
      state.recommendations.push({
        code: course.code,
        name: course.name,
        annotation: original ? (original.annotation || '') : '',
        credits: course.credits || 0,
        category: course.category || '',
        reason: original ? (original.reason || '') : '',
        is_required: original ? !!original.is_required : false,
        prereqs: course.prereqs || [],
      });
    });
    rerender();
  }

  function setStatus(text, kind) {
    const el = document.getElementById('future-save-status');
    if (!el) return;
    el.textContent = text || '';
    if (kind === 'err') {
      el.style.color = 'var(--danger-500, #ef4444)';
    } else if (kind === 'ok') {
      el.style.color = 'var(--success-700, var(--success-500))';
    } else {
      el.style.color = 'var(--text-muted)';
    }
  }

  function showToast(text, kind) {
    const el = document.getElementById('future-toast');
    if (!el) return;
    el.textContent = text;
    el.style.display = 'block';
    el.style.borderColor = kind === 'err'
      ? 'var(--danger-500, #ef4444)'
      : kind === 'ok'
        ? 'var(--success-500)'
        : 'var(--border)';
    clearTimeout(el._timer);
    el._timer = setTimeout(() => { el.style.display = 'none'; }, 3500);
  }

  function doSave() {
    if (inflight) {
      // Retry once the in-flight save finishes — applies the very
      // latest state, so we never persist a stale draft.
      saveTimer = setTimeout(doSave, 250);
      return;
    }
    if (!state.available) return;
    inflight = true;
    setStatus('儲存中…', 'info');
    const body = JSON.stringify({ plan: planForSave(), version: state.planVersion });
    fetch(state.saveUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
        'X-Requested-With': 'XMLHttpRequest',
      },
      body,
    }).then(resp => resp.json().then(d => ({ status: resp.status, data: d })))
      .then(({ status, data }) => {
        inflight = false;
        if (status === 200 && data && data.ok) {
          // Move our baseline forward, otherwise the NEXT save from this
          // tab would quote the token the server just superseded.
          state.planVersion = data.version || data.saved_at || state.planVersion;
          const ts = new Date();
          const hh = String(ts.getHours()).padStart(2, '0');
          const mm = String(ts.getMinutes()).padStart(2, '0');
          setStatus(`已儲存 ${hh}:${mm}`, 'ok');
        } else if (status === 409 && data && data.code === 'stale_plan') {
          // Somebody else (another tab, another device) saved after this
          // page loaded, so our snapshot is older than the stored plan
          // and this write would have erased their courses. The server
          // refused it and sent its copy back: take that, and say
          // plainly that the last change did not persist. Never paint
          // 已儲存 here, and do not re-send — a retry would re-apply the
          // very edit that was just rejected.
          console.warn('UC-9: future plan save refused as stale, reloading server copy');
          clearTimeout(saveTimer);
          state.planVersion = data.version || null;
          applyServerPlan(data.plan_detail);
          setStatus('未儲存：計畫已在其他地方更新', 'err');
          showToast('這份計畫已在其他分頁或裝置更新過，畫面已換成最新版本，剛才的調整沒有儲存，請重新安排。', 'err');
        } else {
          const msg = (data && data.error) || `HTTP ${status}`;
          setStatus(`儲存失敗：${msg}`, 'err');
          showToast(`儲存失敗：${msg}`, 'err');
        }
      })
      .catch(err => {
        inflight = false;
        setStatus('儲存失敗（網路錯誤）', 'err');
        showToast(`儲存失敗：${err && err.message ? err.message : err}`, 'err');
      });
  }

  window.savePlanNow = function () {
    clearTimeout(saveTimer);
    doSave();
  };

  // ------- F26-2: future plan -> candidate pool ------------------------
  // Each editable semester column gets a "加入候選池" button (rendered in
  // renderColumns()) that batch-posts that semester's planned course
  // codes to the shared /planner/candidates/batch-add/ endpoint (the
  // same one the F23 batch-select page uses). This does not touch
  // state.plan or trigger a plan autosave — it only reads the current
  // plan to build the request body.

  function addSemesterToPool(idx) {
    const idxStr = String(idx);
    if (pendingPoolAdd.has(idxStr)) return; // already in flight
    const courses = state.plan[idxStr] || [];
    const codes = courses.map(c => c.code);
    if (!codes.length) {
      showToast('本學期尚未排課，無法加入候選池', 'info');
      return;
    }
    pendingPoolAdd.add(idxStr);
    rerender(); // shows "加入中…" + disables the button for this column

    fetch(state.candidateBatchAddUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-CSRFToken': getCsrfToken(),
        'X-Requested-With': 'XMLHttpRequest',
      },
      body: JSON.stringify({ course_codes: codes }),
    }).then(resp => resp.json().then(data => ({ status: resp.status, data })))
      .then(({ status, data }) => {
        pendingPoolAdd.delete(idxStr);
        rerender();
        if (status === 200 && data && data.ok) {
          const addedN = (data.added || []).length;
          const existsN = (data.skipped_exists || []).length;
          // A future column may list a course already taken this term. The
          // endpoint refuses to pool it (the pool and this term's enrolled
          // set are disjoint), so say so instead of counting it as added.
          const enrolledN = (data.skipped_enrolled || []).length;
          const fullN = (data.skipped_full || []).length;
          const unknownN = (data.unknown || []).length;
          const skippedN = existsN + enrolledN + fullN + unknownN;
          if (skippedN === 0) {
            showToast(`已將本學期 ${addedN} 門課加入候選池`, 'ok');
            return;
          }
          const reasons = [];
          if (existsN) reasons.push(`已在池 ${existsN}`);
          if (enrolledN) reasons.push(`已在本學期課表 ${enrolledN}`);
          if (fullN) reasons.push(`已滿 ${fullN}`);
          if (unknownN) reasons.push(`查無 ${unknownN}`);
          showToast(
            `加入 ${addedN} 門，${skippedN} 門未加（${reasons.join('、')}）`,
            addedN ? 'ok' : 'err',
          );
        } else {
          const msg = (data && data.error) || `HTTP ${status}`;
          showToast(`加入候選池失敗：${msg}`, 'err');
        }
      })
      .catch(err => {
        pendingPoolAdd.delete(idxStr);
        rerender();
        showToast(`加入候選池失敗：${err && err.message ? err.message : err}`, 'err');
      });
  }

  // ------- prereq check ------------------------------------------------

  function allPlacedCodesUpTo(idx) {
    // Codes the student "will have taken" by the end of semester idx-1.
    // Past/current columns ship pre-filled by the server, so anything
    // in plan[0..idx-1] counts as a satisfied prereq.
    const set = new Set();
    for (let i = 0; i < idx; i++) {
      const arr = state.plan[String(i)] || [];
      arr.forEach(c => set.add(c.code));
    }
    return set;
  }

  window.checkPrereqs = function () {
    // Clear previous highlights.
    document.querySelectorAll('.course-chip').forEach(el => {
      el.style.border = '';
      el.removeAttribute('data-prereq-violation');
      el.title = '';
    });

    let violations = 0;
    for (let i = 0; i < 8; i++) {
      const arr = state.plan[String(i)] || [];
      const earlier = allPlacedCodesUpTo(i);
      arr.forEach(course => {
        const pre = course.prereqs || [];
        if (!pre.length) return;
        const missing = pre.filter(p => !earlier.has(p));
        if (missing.length) {
          const chip = document.querySelector(`.course-chip[data-code="${CSS.escape(course.code)}"][data-source="plan"][data-source-idx="${i}"]`);
          if (chip) {
            chip.style.border = '2px solid var(--danger-500, #ef4444)';
            chip.setAttribute('data-prereq-violation', '1');
            chip.title = '尚未先修：' + missing.join('、');
            violations += 1;
          }
        }
      });
    }
    if (violations === 0) {
      showToast('先修依賴檢查通過', 'ok');
    } else {
      showToast(`偵測到 ${violations} 門課的先修課未滿足`, 'err');
    }
  };

  // ------- legacy prereq SVG lines (kept from original render) --------

  function drawLines() {
    const svg = document.getElementById('prereq-svg');
    if (!svg) return;
    const scroller = svg.parentElement; // .future-terms-scroll (overflow-x: auto)

    // The SVG overlay is position:absolute inside the scroller, so it
    // scrolls WITH the content: its (0,0) is the content origin, not the
    // visible box. Two things follow:
    //   1. the canvas must span the scroll CONTENT (scrollWidth/Height),
    //      otherwise lines past the first viewport-width get clipped on
    //      phones where the 280px columns overflow horizontally;
    //   2. endpoints must be content-space coordinates, i.e. viewport
    //      offsets plus scrollLeft/scrollTop, or any redraw while the
    //      user is scrolled lands the lines shifted by the scroll amount.
    // Collapse the overlay before measuring so a previously enlarged SVG
    // can never hold the scroll area open after the content shrinks
    // (e.g. resizing from the scrolled mobile layout back to desktop).
    svg.style.width = '0px';
    svg.style.height = '0px';
    const contentWidth = scroller.scrollWidth;
    const contentHeight = scroller.scrollHeight;
    // Matching the content size exactly cannot inflate scrollWidth in a
    // feedback loop: the overlay starts at the content origin and ends
    // at the content edge, so it adds no scrollable overflow. The
    // explicit style is required because the template's inline
    // width:100%/height:100% would override the attributes alone.
    svg.style.width = contentWidth + 'px';
    svg.style.height = contentHeight + 'px';
    svg.setAttribute('width', contentWidth);
    svg.setAttribute('height', contentHeight);

    const root = scroller.getBoundingClientRect();
    const scrollLeft = scroller.scrollLeft;
    const scrollTop = scroller.scrollTop;

    const allCourses = [];
    Object.values(state.plan).forEach(list => allCourses.push(...list));
    state.recommendations.forEach(c => allCourses.push(c));

    const pairs = [];
    allCourses.forEach(c => {
      const pre = c.prereqs || [];
      pre.forEach(p => pairs.push([p, c.code]));
    });

    document.querySelectorAll('.prereq-warning').forEach(el => el.remove());

    function pos(anchor, side) {
      const el = document.querySelector(`#terms [data-anchor="${CSS.escape(anchor)}"]`);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      // Viewport offset relative to the scroller, shifted into content
      // space so the point stays glued to its card at any scroll offset.
      return {
        x: (side === 'right' ? r.right : r.left) - root.left + scrollLeft,
        y: r.top + r.height / 2 - root.top + scrollTop,
      };
    }

    function termIndex(el) {
      const body = el.closest('.term-body');
      const all = Array.from(document.querySelectorAll('.term-body'));
      return all.indexOf(body);
    }

    let svgHtml = '';
    pairs.forEach(([a, b]) => {
      const elA = document.querySelector(`#terms [data-anchor="${CSS.escape(a)}"]`);
      const elB = document.querySelector(`#terms [data-anchor="${CSS.escape(b)}"]`);
      if (!elA || !elB) return;
      const idxA = termIndex(elA);
      const idxB = termIndex(elB);
      let color = 'var(--accent-500)';
      if (idxA >= idxB) {
        color = 'var(--danger-500, #ef4444)';
        if (!elB.querySelector('.prereq-warning')) {
          const warn = document.createElement('span');
          warn.className = 'prereq-warning absolute -left-1.5 -top-1.5 w-4 h-4 bg-red-500 text-white rounded-full flex items-center justify-center text-[11px] font-bold shadow-sm z-10 cursor-help';
          warn.title = '先修課尚未滿足或順序錯誤';
          warn.innerText = '!';
          elB.appendChild(warn);
        }
      }
      const A = pos(a, 'right');
      const B = pos(b, 'left');
      if (!A || !B) return;
      const dx = Math.abs(B.x - A.x) * 0.45;
      svgHtml += `<path d="M ${A.x} ${A.y} C ${A.x + dx} ${A.y}, ${B.x - dx} ${B.y}, ${B.x} ${B.y}" stroke="${color}" stroke-width="1.5" fill="none" stroke-dasharray="3 3" opacity="0.85"/>`;
      svgHtml += `<circle cx="${A.x}" cy="${A.y}" r="3" fill="${color}"/>`;
      svgHtml += `<circle cx="${B.x}" cy="${B.y}" r="3" fill="${color}"/>`;
    });
    svg.innerHTML = svgHtml;
  }

  // ------- event delegation -------------------------------------------

  function onClick(e) {
    if (wasDragged) {
      // Click synthesized at the end of a drag — swallow it so it never
      // doubles as a tap-to-select.
      wasDragged = false;
      return;
    }
    const act = e.target.closest('[data-act]');
    if (!act) {
      // Not an action button/link — let the tap-to-move flow handle it.
      handleTap(e);
      return;
    }
    const kind = act.dataset.act;
    const code = act.dataset.code;
    if (kind === 'add-to-pool') {
      e.stopPropagation();
      addSemesterToPool(Number(act.dataset.idx));
      return;
    }
    if (kind === 'search-add' && code) {
      e.stopPropagation();
      addSearchResultToTray(code);
      return;
    }
    if (kind === 'remove' && code) {
      e.stopPropagation();
      // Find the placed course and send it back to the tray.
      let found = null;
      let fromIdx = null;
      for (let i = 0; i < 8; i++) {
        const arr = state.plan[String(i)] || [];
        const at = arr.findIndex(c => c.code === code);
        if (at >= 0 && isEditableSemester(i)) {
          found = arr.splice(at, 1)[0];
          fromIdx = i;
          break;
        }
      }
      if (found) {
        const original = (payload.predictions || []).find(p => p.code === found.code);
        state.recommendations.push({
          code: found.code,
          name: found.name,
          credits: found.credits,
          category: found.category,
          reason: original ? (original.reason || '') : '',
          is_required: original ? !!original.is_required : false,
          prereqs: found.prereqs || [],
        });
        rerender();
        queueSave();
      }
      return;
    }
    if (kind === 'open' && code) {
      // On touch screens the course name is the largest tap target on a
      // chip, so a naive tap would constantly yank the user into a new
      // tab instead of picking up the card. For coarse pointers route
      // the tap into the selection flow when the chip is movable;
      // hover-capable (mouse) users keep click-name-to-open. Locked
      // (past/current) chips cannot be selected, so their name still
      // opens the reviews page on touch too.
      const chip = act.closest('.course-chip');
      const movable = chip && chip.dataset.code
        && (chip.dataset.source !== 'plan'
          || isEditableSemester(Number(chip.dataset.sourceIdx)));
      if (movable && window.matchMedia('(hover: none) and (pointer: coarse)').matches) {
        handleTap(e);
        return;
      }
      window.open(`/reviews/${code}/`, '_blank');
    }
  }

  function bindEvents() {
    document.addEventListener('dragstart', onDragStart);
    document.addEventListener('dragover', onDragOver);
    document.addEventListener('drop', onDrop);
    document.addEventListener('dragend', onDragEnd);
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKeyDown);

    // Make the recommendation tray a valid drop target.
    const tray = document.getElementById('predictions');
    if (tray) {
      tray.setAttribute('data-drop', 'tray');
    }

    // Catalog search box feeding the tray.
    const searchInput = document.getElementById('future-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', onSearchInput);
    }
    window.addEventListener('resize', () => requestAnimationFrame(drawLines));
  }

  // ------- bootstrap ---------------------------------------------------

  if (state.available) {
    bindEvents();
    rerender();
    requestAnimationFrame(drawLines);
  }
})();
