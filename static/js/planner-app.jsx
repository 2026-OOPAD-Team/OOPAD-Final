// ============================================================================
// PAIRED FILE — DO NOT EDIT IN ISOLATION
//
// This JSX file is the source of truth for static/js/planner-app.js, its
// hand-compiled (React.createElement, escaped-CJK) twin. There is NO build
// script: the pair is kept in sync BY HAND. EVERY behavioral change MUST be
// applied to BOTH files.
//
// This rule has already been violated once: commit fbb1758 added the mobile
// work (useIsNarrow, DayScheduleList, tap-to-remove overlay, narrowLegible)
// to the .js only, and commit 77a5d51 (#108) then regenerated the .js from
// this stale file, clobbering all of it (-241 lines).
// tests/apps/planner/test_planner_bundle_sync.py guards a marker set that
// must be present in both files.
// ============================================================================
//
// UC-3 (PlannerApp) + UC-4 (CompareApp) React components.
//
// Boot data comes from a <script id="planner-payload" type="application/json">
// or <script id="compare-payload"> block emitted by apps.planner.views.
// Course shape:
//   {code, name, teacher, credits, category, dept, slots: [{d, p: [...]}]}
// where d is 0-indexed (Mon=0..Fri=4) and p is a list of integer period
// numbers (1-15, where 11..15 represent A..E).
//
// No MOCK fallback — if the payload is missing or empty the apps render
// an explicit empty state. The previous mock-data.js dependency is gone.

const { useState, useMemo, useEffect, useRef } = React;

const DAY_LABELS = ['一', '二', '三', '四', '五'];
const PERIOD_LABELS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'A', 'B', 'C', 'D', 'E'];

// Detect coarse (touch) pointers once at module load so removal hints match the input method.
const IS_COARSE_POINTER = typeof window.matchMedia === 'function'
  && window.matchMedia('(hover: none) and (pointer: coarse)').matches;

// Narrow-viewport (phone) detection: drives the list-based schedule rendering
// and stacked layouts. Re-evaluates on media-query change so rotating the
// phone (or resizing the window across 768px) re-renders correctly.
const NARROW_VIEWPORT_QUERY = '(max-width: 767px)';
// CompareApp stacks earlier than PlannerApp: portrait tablets (768-1023px)
// cannot fit side-by-side plan columns, so they reuse the phone layout.
const COMPARE_STACK_QUERY = '(max-width: 1023px)';
function useIsNarrow(query = NARROW_VIEWPORT_QUERY) {
  const [isNarrow, setIsNarrow] = useState(
    () => typeof window.matchMedia === 'function' && window.matchMedia(query).matches,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const mq = window.matchMedia(query);
    const onChange = () => setIsNarrow(mq.matches);
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange);
    return () => {
      if (mq.removeEventListener) mq.removeEventListener('change', onChange);
      else if (mq.removeListener) mq.removeListener(onChange);
    };
  }, [query]);
  return isNarrow;
}

// Course color tokens are driven by CSS — see styles/tokens.css [.course-c0…c6].
function colorIdx(idx) { return idx % 7; }

// Human label for a 1-based period number (11..15 render as A..E).
function _periodLabel(p) {
  return PERIOD_LABELS[p - 1] || String(p);
}

// ─── Payload boot ─────────────────────────────────────────────────────
function _readPayload(id) {
  const el = document.getElementById(id);
  if (!el) return null;
  try {
    return JSON.parse(el.textContent || '{}');
  } catch (e) {
    console.error(`Payload ${id} is not valid JSON`, e);
    return null;
  }
}

function _buildLookup(courses) {
  return Object.fromEntries((courses || []).map((c) => [c.code, c]));
}

function _isConflict(a, b) {
  if (!a || !b) return false;
  for (const sa of a.slots || []) {
    for (const sb of b.slots || []) {
      if (sa.d !== sb.d) continue;
      const aPs = new Set(sa.p);
      if ((sb.p || []).some((p) => aPs.has(p))) return true;
    }
  }
  return false;
}

function _getCookie(name) {
  const match = document.cookie.match(new RegExp('(^|; )' + name + '=([^;]+)'));
  return match ? decodeURIComponent(match[2]) : null;
}

// ─── Candidate-pool group model ───────────────────────────────────────
// Merge the server's full group list (`candidate_groups`: id/name/order,
// INCLUDING empty groups) with the buckets payload (`candidate_buckets`:
// id/label/candidates, non-empty only) into the flat shape the pool
// renders: {id, label, name, candidates:[code], picked, isGroup}.
//   `isGroup`  — a real named group (rename / delete / move-target
//                eligible) vs. an orphan deep-link bucket (e.g. a
//                graduation 建議N bucket) that has codes but no group row.
//   `prev`     — the previous poolGroups, so a still-valid `picked`
//                selection survives a re-sync from a server response.
function _mergePoolGroups(groups, buckets, prev = []) {
  const bucketById = {};
  (buckets || []).forEach((b) => { bucketById[b.id] = b; });
  const prevById = {};
  (prev || []).forEach((g) => { prevById[g.id] = g; });
  const keepPicked = (id, candidates) => {
    const p = prevById[id] && prevById[id].picked;
    return p && candidates.includes(p) ? p : null;
  };
  const out = [];
  const groupIds = new Set();
  (groups || []).forEach((grp, i) => {
    groupIds.add(grp.id);
    const b = bucketById[grp.id];
    const candidates = b ? (b.candidates || []) : [];
    const name = (grp.name || '').trim();
    // Empty groups carry no bucket, so synthesize the same label the
    // server's _bucket_label would produce for a blank-named group.
    const label = b ? b.label : (name || `候選組 ${i + 1}`);
    out.push({
      id: grp.id, label, name, candidates,
      picked: keepPicked(grp.id, candidates), isGroup: true,
    });
  });
  // Orphan buckets: codes with no matching group row. Rendered so a
  // course never vanishes, but not rename/delete/move-target eligible.
  (buckets || []).forEach((b) => {
    if (groupIds.has(b.id)) return;
    const candidates = b.candidates || [];
    out.push({
      id: b.id, label: b.label, name: '', candidates,
      picked: keepPicked(b.id, candidates), isGroup: false,
    });
  });
  return out;
}

// ─── Schedule Grid (renders ``slots: [{d, p:[...]}]`` shape) ────────
function ScheduleGrid({
  courses,
  compact = false,
  mini = false,
  // Phone-legibility mode (compare page on narrow viewports): bumps cell font
  // to >= 11px, clamps long names to two lines and gives the grid a minimum
  // width so the parent .table-scroll wrapper can scroll it horizontally.
  narrowLegible = false,
  removedIds = [],
  addedIds = [],
  // Courses whose 退選 request is still in flight: their remove control is
  // disabled so a second tap can't fire a duplicate drop.
  pendingIds = [],
  onCourseClick,
  onRemove,
}) {
  const map = useMemo(() => {
    const m = {};
    courses.forEach((c, i) => {
      (c.slots || []).forEach((s) =>
        (s.p || []).forEach((p) => {
          m[`${s.d}:${p}`] = { c, ci: colorIdx(i), idx: i };
        }),
      );
    });
    return m;
  }, [courses]);

  // Tap/click-to-select removal path: touch devices have no right-click or
  // Delete key, so selecting a placed course shows a floating remove button.
  // selected = { code, key, anchor } of the tapped course cell (anchor holds
  // the cell's offsets within the grid root for overlay positioning), or null.
  const canRemove = Boolean(onRemove);
  const [selected, setSelected] = useState(null);
  const rootRef = useRef(null);
  useEffect(() => {
    if (!canRemove || !selected) return undefined;
    function onDocPointerDown(e) {
      if (rootRef.current && !rootRef.current.contains(e.target)) setSelected(null);
    }
    function onDocKeyDown(e) {
      if (e.key === 'Escape') setSelected(null);
    }
    document.addEventListener('pointerdown', onDocPointerDown);
    document.addEventListener('keydown', onDocKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onDocPointerDown);
      document.removeEventListener('keydown', onDocKeyDown);
    };
  }, [canRemove, selected]);

  const cellH = mini ? 16 : compact ? (narrowLegible ? 34 : 28) : 38;
  const fontSize = mini ? 7 : compact ? (narrowLegible ? 11 : 10.5) : 12;

  // Floating remove button is rendered as an absolutely-positioned overlay
  // child of the grid root (not inside the selected cell) so the root's
  // overflow-hidden cannot clip it on edge rows. It is anchored to the tapped
  // cell's offsets and clamped to stay fully inside the grid.
  const selectedCourse = canRemove && selected
    ? courses.find((c) => c.code === selected.code) || null
    : null;
  const showOverlay = Boolean(selectedCourse && selected && selected.anchor);
  const removePending = Boolean(
    selectedCourse && pendingIds.includes(selectedCourse.code),
  );
  let overlayTop = 0;
  let overlayLeft = 0;
  if (showOverlay) {
    overlayTop = selected.anchor.top + selected.anchor.height / 2;
    overlayLeft = selected.anchor.left + selected.anchor.width / 2;
    const rootEl = rootRef.current;
    if (rootEl) {
      overlayTop = Math.min(Math.max(overlayTop, 22), Math.max(rootEl.clientHeight - 22, 22));
      overlayLeft = Math.min(Math.max(overlayLeft, 34), Math.max(rootEl.clientWidth - 34, 34));
    }
  }

  return (
    <div ref={rootRef} className="overflow-hidden" style={{
      display: 'grid',
      position: 'relative',
      gridTemplateColumns: `${mini ? 18 : compact ? 28 : 36}px repeat(5, 1fr)`,
      gridAutoRows: cellH + 'px',
      border: '1px solid var(--border)', borderRadius: 'var(--radius)',
      background: 'var(--bg-elevated)', userSelect: 'none',
      ...(narrowLegible ? { minWidth: 430 } : {}),
    }}>
      <div className="tsg-cell tsg-cell-header"></div>
      {DAY_LABELS.map((d, i) =>
        <div key={i} className="tsg-cell tsg-cell-header" style={{ fontSize: mini ? 8 : 11.5 }}>
          {mini ? d : '週' + d}
        </div>,
      )}
      {PERIOD_LABELS.map((p, pi) => (
        <React.Fragment key={p}>
          <div className="tsg-cell tsg-cell-rowhead" style={{ fontSize: mini ? 8 : 11 }}>{p}</div>
          {DAY_LABELS.map((_, di) => {
            // Period index pi is 0-based; backend periods are 1-based.
            const cellKey = `${di}:${pi + 1}`;
            const cell = map[cellKey];
            const isRemoved = cell && removedIds.includes(cell.c.code);
            const isAdded = cell && addedIds.includes(cell.c.code);
            if (!cell) {
              return (
                <div key={di} className="tsg-cell" data-state="empty"
                  onClick={canRemove ? () => setSelected(null) : undefined} />
              );
            }
            const overrideBorder = isRemoved
              ? 'var(--danger-400)'
              : isAdded ? 'var(--success-500)' : null;
            const interactive = Boolean(onCourseClick || onRemove);
            const isSelected = canRemove && selected && selected.code === cell.c.code;
            const isAnchor = isSelected && selected.key === cellKey;
            const activateCell = (e) => {
              onCourseClick?.(cell.c);
              if (canRemove) {
                const el = e && e.currentTarget;
                setSelected({
                  code: cell.c.code,
                  key: cellKey,
                  anchor: el
                    ? { top: el.offsetTop, left: el.offsetLeft, width: el.offsetWidth, height: el.offsetHeight }
                    : null,
                });
              }
            };
            // Destructive: onRemove is a real 退選. The owner of onRemove
            // confirms with the user before anything is sent, so every caller
            // of removeCell inherits that gate.
            const removeCell = () => {
              if (pendingIds.includes(cell.c.code)) return;
              setSelected(null);
              onRemove?.(cell.c);
            };
            return (
              <div key={di} className={`tsg-cell course-c${cell.ci}`} data-state="filled"
                onClick={activateCell}
                // Right-click selects the block and surfaces the floating 移除
                // button; it does NOT remove. A two-finger trackpad tap is far
                // too easy to fire by accident for an irreversible 退選.
                onContextMenu={(e) => { e.preventDefault(); activateCell(e); }}
                title={cell.c.annotation || undefined}
                {...(interactive ? {
                  // While this cell anchors the floating remove <button>, drop its own
                  // role="button" to avoid a nested-interactive ARIA violation.
                  role: isAnchor ? undefined : 'button',
                  tabIndex: 0,
                  'aria-label': cell.c.name,
                  onKeyDown: (e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      activateCell(e);
                    } else if (e.key === 'Delete') {
                      // Delete keeps the keyboard removal path (the floating
                      // 移除 button sits after 40 cells in tab order), but the
                      // confirmation in onRemove still has to be cleared.
                      // Backspace is deliberately NOT bound: users press it
                      // reflexively to go back, and a 退選 cannot be undone.
                      e.preventDefault();
                      removeCell();
                    }
                  },
                } : {})}
                style={{
                  margin: '-0.5px',
                  cursor: interactive ? 'pointer' : 'default',
                  position: 'relative',
                  ...(overrideBorder ? { border: `1px solid ${overrideBorder}` } : {}),
                  outline: isAdded ? '1.5px solid var(--success-500)'
                    : isRemoved ? '1.5px solid var(--danger-400)'
                      : isSelected ? '2px solid var(--primary-700)' : 'none',
                  outlineOffset: '-1.5px',
                }}>
                <div style={{
                  position: 'absolute', inset: 0, padding: mini ? 1 : 3,
                  display: 'flex', flexDirection: 'column',
                  justifyContent: 'center', alignItems: 'center',
                  fontSize, fontWeight: 600,
                  textAlign: 'center', lineHeight: 1.1,
                  textDecoration: isRemoved ? 'line-through' : 'none',
                  opacity: isRemoved ? 0.6 : 1,
                }}>
                  {narrowLegible ? (
                    <span style={{
                      display: '-webkit-box',
                      WebkitBoxOrient: 'vertical',
                      WebkitLineClamp: 2,
                      overflow: 'hidden',
                      maxWidth: '100%',
                    }}>{cell.c.name}</span>
                  ) : cell.c.name}
                  {!mini && !compact &&
                    <span style={{ fontWeight: 400, opacity: 0.7, fontSize: 9.5 }}>{cell.c.code}</span>}
                </div>
              </div>
            );
          })}
        </React.Fragment>
      ))}
      {showOverlay && (
        <button
          type="button"
          aria-label={`移除 ${selectedCourse.name}`}
          disabled={removePending}
          onClick={(e) => {
            e.stopPropagation();
            setSelected(null);
            onRemove?.(selectedCourse);
          }}
          style={{
            position: 'absolute',
            top: overlayTop,
            left: overlayLeft,
            transform: 'translate(-50%, -50%)',
            zIndex: 40,
            minWidth: 64, minHeight: 40, padding: '0 12px',
            border: '1px solid var(--danger-400)',
            borderRadius: 'var(--radius)',
            background: 'var(--danger-600)',
            color: '#fff',
            fontSize: 12, fontWeight: 600,
            cursor: removePending ? 'wait' : 'pointer',
            opacity: removePending ? 0.6 : 1,
            boxShadow: '0 2px 8px rgba(0,0,0,.25)',
          }}
        >
          {removePending ? '移除中…' : '移除'}
        </button>
      )}
    </div>
  );
}

// ─── Candidate chip in the pool ───────────────────────────────────────
function CandidateChip({
  course, status, onToggle, onEnroll, enrollState, onRemove, removeState,
  // Move-to-group control: `moveTargets` is the other groups this course
  // can move into ([{id, label}]); when empty the dropdown is hidden.
  moveTargets, onMove, moveState,
}) {
  const conflict = status === 'conflict';
  const selected = status === 'selected';
  const enrolling = enrollState === 'saving';
  const enrollError = enrollState && enrollState.startsWith('error:')
    ? enrollState.slice(6) : '';
  const removing = removeState === 'saving';
  const removeError = removeState && removeState.startsWith('error:')
    ? removeState.slice(6) : '';
  const moving = moveState === 'saving';
  const moveError = moveState && moveState.startsWith('error:')
    ? moveState.slice(6) : '';
  // ~28px square suits mouse pointers; coarse (touch) pointers get a
  // >= 40px effective target so the X is comfortably tappable.
  const removeSize = IS_COARSE_POINTER ? 40 : 28;
  return (
    <div onClick={() => onToggle?.(course)}
      role="button"
      tabIndex={0}
      aria-pressed={selected}
      aria-disabled={conflict}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onToggle?.(course);
        }
      }}
      style={{
      background: selected ? 'var(--primary-700)' : conflict ? 'var(--danger-50)' : 'var(--bg-elevated)',
      color: selected ? '#fff' : conflict ? 'var(--danger-700)' : 'var(--text)',
      border: `1px solid ${selected ? 'var(--primary-700)' : conflict ? 'var(--danger-400)' : 'var(--border)'}`,
      borderRadius: 'var(--radius)', padding: '8px 10px',
      cursor: 'pointer', fontSize: 13,
      display: 'flex', alignItems: 'center', gap: 8,
      transition: 'all .12s',
    }}>
      <div className="flex-1 min-w-0">
        <p style={{ fontWeight: 600, fontSize: 13 }} title={course.annotation || undefined}>{course.name}</p>
        <p style={{ fontSize: 11, opacity: 0.75, fontFamily: 'var(--font-mono)' }}>
          {course.teacher} · {course.credits} 學分 · {course.code}
        </p>
        {enrollError && (
          <p style={{ fontSize: 10.5, color: selected ? '#fff' : 'var(--danger-600)' }}>{enrollError}</p>
        )}
        {removeError && (
          <p style={{ fontSize: 10.5, color: selected ? '#fff' : 'var(--danger-600)' }}>{removeError}</p>
        )}
        {moveError && (
          <p style={{ fontSize: 10.5, color: selected ? '#fff' : 'var(--danger-600)' }}>{moveError}</p>
        )}
      </div>
      {onMove && moveTargets && moveTargets.length > 0 && (
        <select
          aria-label="移到其他組"
          title="移到另一組（表達二選一替代）"
          value=""
          disabled={moving}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
          onChange={(e) => { const t = e.target.value; if (t) onMove(course, t); }}
          style={{
            flexShrink: 0, maxWidth: 96, fontSize: 11,
            padding: '4px 6px', borderRadius: 'var(--radius)',
            border: '1px solid currentColor', background: 'transparent',
            color: 'inherit', cursor: moving ? 'wait' : 'pointer',
            opacity: moving ? 0.5 : 0.85,
          }}
        >
          <option value="">{moving ? '移動中…' : '移到…'}</option>
          {moveTargets.map((t) => (
            <option key={t.id} value={t.id}>{t.label}</option>
          ))}
        </select>
      )}
      {conflict && <span className="badge badge-conflict" style={{ flexShrink: 0 }}>衝堂</span>}
      {!conflict && onEnroll && (
        <button
          type="button"
          disabled={enrolling}
          title="直接加入本學期已選課程"
          onClick={(e) => { e.stopPropagation(); onEnroll(course); }}
          style={{
            flexShrink: 0, fontSize: 11, padding: '4px 8px',
            borderRadius: 'var(--radius)', cursor: enrolling ? 'wait' : 'pointer',
            border: '1px solid currentColor', background: 'transparent',
            color: 'inherit', opacity: 0.9,
          }}
        >
          {enrolling ? '選課中…' : '直接選課'}
        </button>
      )}
      {selected && <span style={{ fontSize: 11, opacity: 0.85 }}>✓</span>}
      {onRemove && (
        <button
          type="button"
          aria-label="移除候選"
          title="從候選池移除"
          disabled={removing}
          onClick={(e) => { e.stopPropagation(); onRemove(course); }}
          onKeyDown={(e) => e.stopPropagation()}
          style={{
            flexShrink: 0,
            width: removeSize, height: removeSize, padding: 0,
            display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
            border: '1px solid currentColor',
            borderRadius: 'var(--radius)',
            background: 'transparent', color: 'inherit',
            opacity: removing ? 0.45 : 0.75,
            fontSize: 13, lineHeight: 1,
            cursor: removing ? 'wait' : 'pointer',
          }}
        >
          ✕
        </button>
      )}
    </div>
  );
}

// ─── Day-grouped schedule list (phone) ───────────────────────────────
// Phone-only replacement for the 5-column ScheduleGrid: one card per weekday
// listing that day's placed courses sorted by period, each with its own
// remove button. The 5-column grid is unreadable at ~30px-wide columns.
function DayScheduleList({ courses, onRemove, pendingIds = [] }) {
  const days = useMemo(() => {
    const byDay = DAY_LABELS.map(() => []);
    courses.forEach((c, i) => {
      (c.slots || []).forEach((s) => {
        if (s.d == null || s.d < 0 || s.d >= byDay.length) return;
        const periods = (s.p || []).slice().sort((a, b) => a - b);
        if (periods.length === 0) return;
        byDay[s.d].push({
          course: c,
          ci: colorIdx(i),
          start: periods[0],
          end: periods[periods.length - 1],
        });
      });
    });
    byDay.forEach((rows) => rows.sort((a, b) => a.start - b.start));
    return byDay;
  }, [courses]);
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {days.map((rows, di) => (
        <div key={di} className="app-card p-3">
          <p style={{ fontSize: 12.5, fontWeight: 600, marginBottom: rows.length ? 4 : 2 }}>
            {'週' + DAY_LABELS[di]}
          </p>
          {rows.length === 0 ? (
            <p style={{ fontSize: 12, color: 'var(--text-muted)' }}>無課程</p>
          ) : rows.map((row, ri) => {
            const pending = pendingIds.includes(row.course.code);
            return (
            <div key={`${row.course.code}:${row.start}`}
              style={{
                display: 'flex', alignItems: 'center', gap: 10,
                minHeight: 44, padding: '4px 0',
                borderTop: ri === 0 ? 'none' : '1px solid var(--border)',
              }}>
              <span style={{
                flexShrink: 0, minWidth: 56, fontSize: 11,
                fontFamily: 'var(--font-mono)', color: 'var(--text-muted)',
              }}>
                {row.start === row.end
                  ? `第${_periodLabel(row.start)}節`
                  : `第${_periodLabel(row.start)}-${_periodLabel(row.end)}節`}
              </span>
              <div className="flex-1 min-w-0">
                <p className="u-clamp-2" style={{ fontSize: 13, fontWeight: 600, lineHeight: 1.25 }}>
                  {row.course.name}
                </p>
                <p style={{ fontSize: 10.5, color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                  {row.course.code}
                </p>
              </div>
              {onRemove && (
                <button
                  type="button"
                  aria-label={`移除 ${row.course.name}`}
                  disabled={pending}
                  onClick={() => onRemove(row.course)}
                  style={{
                    flexShrink: 0, minHeight: 40, minWidth: 56, padding: '0 10px',
                    border: '1px solid var(--danger-400)',
                    borderRadius: 'var(--radius)',
                    background: 'transparent',
                    color: 'var(--danger-600)',
                    fontSize: 12, fontWeight: 600,
                    opacity: pending ? 0.5 : 1,
                    cursor: pending ? 'wait' : 'pointer',
                  }}
                >
                  {pending ? '移除中…' : '移除'}
                </button>
              )}
            </div>
            );
          })}
        </div>
      ))}
    </div>
  );
}

// ═══════════════════════ PLANNER (UC-3) ═══════════════════════
// Monotonically increasing ticket for candidate-remove requests. Two quick
// removals can resolve out of order on the network; without the ticket the
// stale buckets response would be applied last and visually resurrect a
// chip the later request already removed. Module-level is fine because
// PlannerApp mounts once per page.
let removeRequestSeq = 0;

// Shared POST for the candidate-group CRUD endpoints. Form-encoded body
// (the server reads request.POST), plus X-CSRFToken and
// Accept: application/json so the view takes its JSON branch — the same
// transport removeCandidate uses. Resolves to {ok, status, data}.
function _postCandidateGroup(url, params) {
  return fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded',
      'X-CSRFToken': _getCookie('csrftoken') || '',
      Accept: 'application/json',
    },
    body: new URLSearchParams(params).toString(),
  }).then((r) => r.json().then((data) => ({ ok: r.ok, status: r.status, data })));
}

// ─── Inline-renamable group heading ──────────────────────────────────
// Click the label to edit it; Enter or blur commits a rename (skipped
// when unchanged), Escape cancels. Only real groups (isGroup) are
// editable — an orphan bucket renders a static label. `state` is the
// per-group rename state ('saving' | 'error:<message>' | '').
function GroupHeader({ group, state, onRename }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(group.name || '');
  // Guards against Enter-then-blur (or unmount-blur) firing rename twice.
  const doneRef = useRef(false);
  const saving = state === 'saving';
  const error = state && state.startsWith('error:') ? state.slice(6) : '';
  const begin = () => {
    if (!group.isGroup || saving) return;
    doneRef.current = false;
    setDraft(group.name || '');
    setEditing(true);
  };
  const commit = () => {
    if (doneRef.current) return;
    doneRef.current = true;
    setEditing(false);
    const next = draft.trim();
    if (next !== (group.name || '')) onRename(group.id, next);
  };
  const cancel = () => { doneRef.current = true; setEditing(false); };
  return (
    <div className="min-w-0 flex-1">
      {editing ? (
        <input
          autoFocus
          value={draft}
          placeholder="組別名稱"
          onClick={(e) => e.stopPropagation()}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === 'Enter') { e.preventDefault(); commit(); }
            else if (e.key === 'Escape') { e.preventDefault(); cancel(); }
          }}
          style={{
            width: '100%', fontSize: 12, fontWeight: 600,
            padding: '2px 6px', color: 'var(--text)',
            border: '1px solid var(--primary-700)',
            borderRadius: 'var(--radius)', background: 'var(--bg-elevated)',
          }}
        />
      ) : (
        <button
          type="button"
          onClick={begin}
          title={group.isGroup ? '點一下改名' : undefined}
          disabled={saving || !group.isGroup}
          className="truncate"
          style={{
            display: 'block', maxWidth: '100%', textAlign: 'left',
            fontSize: 12, fontWeight: 600, color: 'var(--text-muted)',
            background: 'transparent', border: 'none', padding: 0,
            cursor: group.isGroup ? 'text' : 'default',
            opacity: saving ? 0.6 : 1,
          }}
        >
          {saving ? '儲存中…' : group.label}
        </button>
      )}
      {error && (
        <p style={{ fontSize: 10.5, color: 'var(--danger-600)', marginTop: 2 }}>{error}</p>
      )}
    </div>
  );
}

function PlannerApp() {
  const payload = useMemo(() => _readPayload('planner-payload') || {}, []);
  const lookup = useMemo(() => _buildLookup(payload.all_courses), [payload]);
  const isNarrow = useIsNarrow();

  const [addedCodes, setAddedCodes] = useState(payload.enrolled_codes || []);
  // poolGroups merges the full group list (incl. empty groups) with the
  // per-group candidate buckets — see _mergePoolGroups.
  const [poolGroups, setPoolGroups] = useState(
    () => _mergePoolGroups(payload.candidate_groups, payload.candidate_buckets, []),
  );
  // UC-3 step 4 — combo save state, keyed by the combo's code list.
  // Values: 'saving' | 'saved:<version_id>' | 'error:<message>'.
  const [saveStates, setSaveStates] = useState({});
  // 直接選課 per-chip state: 'saving' | 'error:<message>'. A successful
  // enroll adds the code to addedCodes, which removes the chip from the
  // pool (the course now lives on the left grid).
  const [enrollStates, setEnrollStates] = useState({});
  // Candidate-pool removal per-chip state, keyed by `${bucketId}:${code}`.
  // Values: 'saving' | 'error:<message>'.
  const [removeStates, setRemoveStates] = useState({});
  // 從課表移除 (退選) per-course state, keyed by course code. Values:
  // 'saving' | 'error:<message>'. Removal is a real server transition, so
  // the grid disables the control while it is in flight and surfaces a
  // failure instead of pretending the course is gone.
  const [dropStates, setDropStates] = useState({});
  // Group-management states. createState is a single value; the rest are
  // keyed by group id (rename / delete) or course code (move).
  // Values: 'saving' | 'error:<message>' | ''.
  const [createState, setCreateState] = useState('');
  const [renameStates, setRenameStates] = useState({});
  const [deleteStates, setDeleteStates] = useState({});
  const [moveStates, setMoveStates] = useState({});

  function enrollCourse(course) {
    if (!payload.enroll_url) return;
    setEnrollStates((s) => ({ ...s, [course.code]: 'saving' }));
    fetch(payload.enroll_url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': _getCookie('csrftoken') || '',
      },
      body: JSON.stringify({ course_code: course.code }),
    })
      .then((r) => r.json().then((data) => ({ ok: r.ok, data })))
      .then(({ ok, data }) => {
        if (ok && data.ok) {
          setEnrollStates((s) => ({ ...s, [course.code]: '' }));
          setAddedCodes((codes) => (
            codes.includes(course.code) ? codes : [...codes, course.code]
          ));
          // The server takes the course out of the candidate pool on a
          // successful 選課 and echoes the fresh pool back, so the chip
          // disappears for real (not just from the render) and the group's
          // 選 1 / N count follows without a reload.
          if (data.groups || data.buckets) {
            setPoolGroups((prev) => _mergePoolGroups(data.groups, data.buckets, prev));
          }
        } else {
          setEnrollStates((s) => ({
            ...s, [course.code]: 'error:' + (data.error || '選課失敗'),
          }));
        }
      })
      .catch(() => {
        setEnrollStates((s) => ({
          ...s, [course.code]: 'error:連線失敗，請再試一次',
        }));
      });
  }

  // Drop a candidate from the persisted pool (planner:candidate-remove),
  // then sync poolGroups from the returned buckets so the chip disappears
  // without a reload. Picks that survive the removal are preserved; a pick
  // referencing the removed code resets to null.
  function removeCandidate(groupId, course) {
    const stateKey = `${groupId}:${course.code}`;
    const requestSeq = ++removeRequestSeq;
    setRemoveStates((s) => ({ ...s, [stateKey]: 'saving' }));
    fetch('/planner/candidates/remove/', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        'X-CSRFToken': _getCookie('csrftoken') || '',
        Accept: 'application/json',
      },
      body: new URLSearchParams({ course_code: course.code, bucket: groupId }).toString(),
    })
      .then((r) => r.json().then((data) => ({ ok: r.ok, data })))
      .then(({ ok, data }) => {
        if (ok && data.ok) {
          setRemoveStates((s) => {
            const next = { ...s };
            delete next[stateKey];
            return next;
          });
          // Only the latest request may sync poolGroups: a stale
          // response reflects an older server pool state and would
          // resurrect chips a newer removal already dropped.
          if (requestSeq !== removeRequestSeq) return;
          // Remove now returns the full {groups, buckets} (problem B), so we
          // rebuild via _mergePoolGroups exactly like the group-CRUD path: a
          // user-created empty group this removal did NOT drain survives as
          // an empty column instead of vanishing until reload. Live picks
          // carry forward through `prev`.
          setPoolGroups((prev) => _mergePoolGroups(data.groups, data.buckets, prev));
        } else {
          setRemoveStates((s) => ({
            ...s,
            [stateKey]: 'error:' + (
              data.reason === 'anonymous' ? '請先登入' : (data.error || '移除失敗，請重試')
            ),
          }));
        }
      })
      .catch(() => {
        setRemoveStates((s) => ({ ...s, [stateKey]: 'error:連線失敗，請再試一次' }));
      });
  }

  // Every group-CRUD success returns the full {groups, buckets}, so we
  // rebuild poolGroups from both (preserving live picks via prev).
  function syncPoolFromGroupResponse(data) {
    setPoolGroups((prev) => _mergePoolGroups(data.groups, data.buckets, prev));
  }

  // Create an empty group. The user then moves courses into it to express
  // "these are alternatives — pick one".
  function createGroup() {
    setCreateState('saving');
    _postCandidateGroup('/planner/candidates/group/create/', { name: '' })
      .then(({ ok, data }) => {
        if (ok && data.ok) {
          setCreateState('');
          syncPoolFromGroupResponse(data);
        } else {
          setCreateState('error:' + (
            data.reason === 'anonymous' ? '請先登入' : (data.error || '新增組失敗')
          ));
        }
      })
      .catch(() => setCreateState('error:連線失敗，請再試一次'));
  }

  function renameGroup(groupId, name) {
    setRenameStates((s) => ({ ...s, [groupId]: 'saving' }));
    _postCandidateGroup('/planner/candidates/group/rename/', { group_id: groupId, name })
      .then(({ ok, data }) => {
        if (ok && data.ok) {
          setRenameStates((s) => {
            const next = { ...s };
            delete next[groupId];
            return next;
          });
          syncPoolFromGroupResponse(data);
        } else {
          setRenameStates((s) => ({
            ...s,
            [groupId]: 'error:' + (
              data.reason === 'anonymous' ? '請先登入' : (data.error || '改名失敗，請重試')
            ),
          }));
        }
      })
      .catch(() => setRenameStates((s) => ({ ...s, [groupId]: 'error:連線失敗，請再試一次' })));
  }

  // "拆成獨立組": delete the group, re-homing each course into its own
  // single-course group (the server's delete endpoint does the re-home).
  function splitGroup(groupId) {
    setDeleteStates((s) => ({ ...s, [groupId]: 'saving' }));
    _postCandidateGroup('/planner/candidates/group/delete/', { group_id: groupId })
      .then(({ ok, data }) => {
        if (ok && data.ok) {
          setDeleteStates((s) => {
            const next = { ...s };
            delete next[groupId];
            return next;
          });
          syncPoolFromGroupResponse(data);
        } else {
          setDeleteStates((s) => ({
            ...s,
            [groupId]: 'error:' + (
              data.reason === 'anonymous' ? '請先登入' : (data.error || '拆組失敗，請重試')
            ),
          }));
        }
      })
      .catch(() => setDeleteStates((s) => ({ ...s, [groupId]: 'error:連線失敗，請再試一次' })));
  }

  // Move a course into an existing group (merging two courses into one
  // group is how a student expresses "these two are alternatives"). A
  // full target (5 courses) comes back 409 with a user-visible message.
  function moveCourseToGroup(code, targetGroupId) {
    setMoveStates((s) => ({ ...s, [code]: 'saving' }));
    _postCandidateGroup('/planner/candidates/group/move/', {
      code, target_group_id: targetGroupId,
    })
      .then(({ ok, status, data }) => {
        if (ok && data.ok) {
          setMoveStates((s) => {
            const next = { ...s };
            delete next[code];
            return next;
          });
          syncPoolFromGroupResponse(data);
        } else {
          const msg = status === 409
            ? (data.error || '目標組已滿，無法再加入')
            : data.reason === 'anonymous'
              ? '請先登入'
              : (data.error || '移動失敗，請重試');
          setMoveStates((s) => ({ ...s, [code]: 'error:' + msg }));
        }
      })
      .catch(() => setMoveStates((s) => ({ ...s, [code]: 'error:連線失敗，請再試一次' })));
  }

  function saveCombo(comboKey, courses, name) {
    if (!payload.save_version_url) return;
    setSaveStates((s) => ({ ...s, [comboKey]: 'saving' }));
    fetch(payload.save_version_url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': _getCookie('csrftoken') || '',
      },
      body: JSON.stringify({ name, course_codes: courses.map((c) => c.code) }),
    })
      .then((r) => r.json().then((data) => ({ ok: r.ok, data })))
      .then(({ ok, data }) => {
        if (ok && data.ok) {
          setSaveStates((s) => ({ ...s, [comboKey]: 'saved:' + data.version_id }));
        } else {
          setSaveStates((s) => ({ ...s, [comboKey]: 'error:' + (data.error || '儲存失敗') }));
        }
      })
      .catch(() => {
        setSaveStates((s) => ({ ...s, [comboKey]: 'error:連線失敗，請再試一次' }));
      });
  }

  const added = useMemo(
    () => addedCodes.map((code) => lookup[code]).filter(Boolean),
    [addedCodes, lookup],
  );

  function toggleCandidate(groupId, courseCode) {
    setPoolGroups((gs) =>
      gs.map((g) =>
        g.id === groupId
          ? { ...g, picked: g.picked === courseCode ? null : courseCode }
          : g,
      ),
    );
  }

  // 移除 on the schedule is a real 退選: POST planner:drop, which flips this
  // term's enrollment row to DROPPED. The old handler only filtered client
  // state, so the course came back on the next load and kept counting in
  // my-schedules, the credit total, the conflict checks and the graduation
  // math. The new schedule comes from the response — never an optimistic
  // filter — and a failure stays visible next to the grid.
  function removeFromAdded(c) {
    if (!payload.drop_url || dropStates[c.code] === 'saving') return;
    // Single confirmation gate for every removal affordance: the floating
    // 移除 button, the phone day-list button and the Delete key all land
    // here. The drop is irreversible in practice — the freed seat can be
    // taken immediately and re-enrolling then returns 409 名額已滿 — so the
    // prompt names the course to separate a misclick from an intention.
    // window.confirm is the idiom already used for the graduation
    // identity-removal forms.
    const confirmed = window.confirm(
      `確定要退選「${c.name}」（${c.code}）？\n`
      + '此操作會立即釋出名額，若名額被他人補走就無法加回。',
    );
    if (!confirmed) return;
    setDropStates((s) => ({ ...s, [c.code]: 'saving' }));
    fetch(payload.drop_url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': _getCookie('csrftoken') || '',
      },
      body: JSON.stringify({ course_code: c.code }),
    })
      .then((r) => r.json().then((data) => ({ ok: r.ok, data })))
      .then(({ ok, data }) => {
        if (ok && data.ok) {
          setDropStates((s) => {
            const next = { ...s };
            delete next[c.code];
            return next;
          });
          // Only adopt a schedule the server actually sent. `|| []`
          // would turn a response missing the key into "you have no
          // courses" and blank the whole grid; keeping the previous
          // state makes that failure inert instead.
          if (Array.isArray(data.enrolled_codes)) {
            setAddedCodes(data.enrolled_codes);
          }
        } else {
          setDropStates((s) => ({
            ...s, [c.code]: 'error:' + (data.error || '退選失敗，請重試'),
          }));
        }
      })
      .catch(() => {
        setDropStates((s) => ({
          ...s, [c.code]: 'error:連線失敗，請再試一次',
        }));
      });
  }

  const droppingCodes = useMemo(
    () => Object.keys(dropStates).filter((code) => dropStates[code] === 'saving'),
    [dropStates],
  );
  const dropErrors = useMemo(
    () => Object.entries(dropStates)
      .filter(([, state]) => state.startsWith('error:'))
      .map(([code, state]) => ({ code, message: state.slice(6) })),
    [dropStates],
  );

  // Generate combinations: Cartesian product of one pick per bucket.
  // Enrolled codes are dropped from the SOURCE, not just from the chip
  // render: a candidate already on the schedule conflicts with its own
  // enrolled copy, which rejected every combination and emptied the whole
  // 可行方案組合 section. The server keeps the two sets disjoint on enroll;
  // this filter makes a stale pool unable to resurrect the bug.
  const combos = useMemo(() => {
    if (poolGroups.length === 0) return [];
    const variations = poolGroups.map((g) =>
      (g.candidates || [])
        .filter((code) => !addedCodes.includes(code))
        .map((code) => lookup[code])
        .filter(Boolean),
    );
    let combos = [[]];
    variations.forEach((opts) => {
      if (opts.length === 0) return;
      combos = combos.flatMap((prev) => opts.map((o) => [...prev, o]));
    });
    const valid = combos.filter((combo) => {
      const all = [...added, ...combo];
      for (let i = 0; i < all.length; i++) {
        for (let j = i + 1; j < all.length; j++) {
          if (_isConflict(all[i], all[j])) return false;
        }
      }
      return true;
    });
    return valid.slice(0, 6);
  }, [poolGroups, addedCodes, lookup, added]);

  const totalCredits = added.reduce((s, c) => s + (c.credits || 0), 0);

  return (
    <div style={{ minHeight: '100%', background: 'var(--bg)' }}>
      <div style={{ maxWidth: 1280, margin: '0 auto', padding: isNarrow ? '16px' : '24px' }}>
        <div className="flex items-baseline justify-between mb-1">
          <h1 className="text-[24px] font-bold tracking-tight">課表編輯</h1>
          {payload.student?.name && (
            <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
              {payload.student.name}
            </span>
          )}
        </div>
        <p className="text-sm mb-5" style={{ color: 'var(--text-muted)' }}>
          左側是已加入的課程，右側是候選池。每個時段挑一門候選，自動排列組合不衝堂方案。
        </p>

        {!payload.available && (
          <div className="app-card p-5 text-[13.5px]" style={{ color: 'var(--text-muted)' }}>
            尚未登入學生帳號 — 請從 <a className="underline" href="/login/" style={{ color: 'var(--primary-700)' }}>登入頁</a>
            登入後再回到這個頁面。
          </div>
        )}

        {payload.available && (
          <div style={{ display: 'grid', gap: 20, gridTemplateColumns: isNarrow ? '1fr' : '1.2fr 1fr' }}>
            {/* LEFT — current schedule */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-semibold">我的課表</p>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    已加入 {added.length} 門 · {totalCredits} 學分
                  </p>
                </div>
              </div>
              {isNarrow
                ? <DayScheduleList courses={added} onRemove={removeFromAdded} pendingIds={droppingCodes} />
                : <ScheduleGrid courses={added} onRemove={removeFromAdded} pendingIds={droppingCodes} />}
              <p className="text-[11px]" style={{ color: 'var(--text-soft)' }}>
                {isNarrow
                  ? '按各列右側的「移除」可退選該課程，送出前會再確認一次'
                  : IS_COARSE_POINTER
                    ? '點選課程後按「移除」可退選該課程，送出前會再確認一次'
                    : '點選或右鍵課程方塊後按「移除」可退選（選取後按 Delete 亦可），送出前會再確認一次'}
              </p>
              {dropErrors.map((e) => (
                <p key={e.code} className="text-[11px]" style={{ color: 'var(--danger-600)' }}>
                  {e.code}：{e.message}
                </p>
              ))}
            </div>

            {/* RIGHT — candidate pool */}
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-semibold">候選池</p>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={createState === 'saving'}
                  onClick={createGroup}
                  title="新增一個空的候選組，稍後把課移進來"
                  style={{ fontSize: 12, flexShrink: 0 }}
                >
                  {createState === 'saving' ? '新增中…' : '＋ 新增組'}
                </button>
              </div>
              {createState.startsWith('error:') && (
                <p className="text-[11px]" style={{ color: 'var(--danger-600)' }}>{createState.slice(6)}</p>
              )}
              {/* Problem A: ?slot= suggestions were dropped because the pool
                  hit MAX_POOL_COURSES — surface it rather than silently
                  truncating the merge. */}
              {payload.candidate_pool_full && (
                <p className="text-[11px]" style={{ color: 'var(--danger-600)' }}>候選池已達上限，部分建議未加入</p>
              )}
              {poolGroups.length === 0 ? (
                <div className="app-card p-4 text-[12.5px]" style={{ color: 'var(--text-muted)' }}>
                  候選池是空的 — 用上方排課工具的
                  「<a className="underline" href="/planner/batch-add/" style={{ color: 'var(--primary-700)' }}>批次加入</a>」挑課加入，
                  或到「<a className="underline" href="/planner/empty-slots/" style={{ color: 'var(--primary-700)' }}>空堂推薦</a>」看哪些課塞得進你的空堂。
                </div>
              ) : (
                <div className="space-y-3">
                  {poolGroups.map((g) => {
                    // A candidate already on the schedule (e.g. just
                    // direct-enrolled) is no longer a candidate — it lives on
                    // the left grid now. The server drops it from the pool on
                    // enrollment; this guard keeps a stale pool from showing
                    // it, and the 選 1 / N count follows what is rendered.
                    const visible = (g.candidates || []).filter(
                      (cid) => !addedCodes.includes(cid),
                    );
                    // Other real groups this group's courses can move into.
                    const moveTargets = poolGroups
                      .filter((x) => x.isGroup && x.id !== g.id)
                      .map((x) => ({ id: x.id, label: x.label }));
                    return (
                      <div key={g.id} className="app-card p-3">
                        <div className="flex items-center justify-between gap-2 mb-2">
                          <GroupHeader group={g} state={renameStates[g.id] || ''} onRename={renameGroup} />
                          <span className="text-[11px]" style={{ color: 'var(--text-soft)', flexShrink: 0 }}>
                            選 1 / {visible.length}
                          </span>
                        </div>
                        {visible.length === 0 ? (
                          <p style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                            空組，用其他課卡的「移到」把課移進來
                          </p>
                        ) : (
                          <div className="space-y-2">
                            {visible.map((cid) => {
                              const c = lookup[cid];
                              if (!c) return null;
                              const conflict = added.some((a) => _isConflict(a, c));
                              const status = g.picked === cid
                                ? 'selected' : conflict ? 'conflict' : 'default';
                              return (
                                <CandidateChip
                                  key={cid}
                                  course={c}
                                  status={status}
                                  onToggle={() => !conflict && toggleCandidate(g.id, cid)}
                                  onEnroll={enrollCourse}
                                  enrollState={enrollStates[cid] || ''}
                                  onRemove={(course) => removeCandidate(g.id, course)}
                                  removeState={removeStates[`${g.id}:${cid}`] || ''}
                                  moveTargets={moveTargets}
                                  onMove={(course, targetId) => moveCourseToGroup(course.code, targetId)}
                                  moveState={moveStates[cid] || ''}
                                />
                              );
                            })}
                          </div>
                        )}
                        {g.isGroup && visible.length > 1 && (
                          <div style={{ marginTop: 8 }}>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              disabled={deleteStates[g.id] === 'saving'}
                              onClick={() => splitGroup(g.id)}
                              title="把這組每門課拆成各自獨立的一組"
                              style={{ fontSize: 11 }}
                            >
                              {deleteStates[g.id] === 'saving' ? '處理中…' : '拆成獨立組'}
                            </button>
                            {deleteStates[g.id] && deleteStates[g.id].startsWith('error:') && (
                              <p style={{ fontSize: 10.5, color: 'var(--danger-600)', marginTop: 4 }}>
                                {deleteStates[g.id].slice(6)}
                              </p>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Generated combinations */}
        {payload.available && combos.length > 0 && (
          <div className="mt-8">
            <div className="flex items-baseline justify-between mb-3">
              <h2 className="text-[18px] font-semibold">可行方案組合 · {combos.length} 個</h2>
              <a href="/planner/compare/" className="btn btn-secondary btn-sm">並排比較 →</a>
            </div>
            <div className="grid gap-3" style={{ gridTemplateColumns: isNarrow ? '1fr' : 'repeat(3, 1fr)' }}>
              {combos.map((combo, i) => {
                const all = [...added, ...combo];
                const total = all.reduce((s, c) => s + (c.credits || 0), 0);
                const occupiedSlots = new Set();
                all.forEach((c) => (c.slots || []).forEach((s) =>
                  (s.p || []).forEach((p) => occupiedSlots.add(`${s.d}:${p}`))));
                const empty = 75 - occupiedSlots.size;
                const comboKey = all.map((c) => c.code).sort().join(',');
                const state = saveStates[comboKey] || '';
                const saving = state === 'saving';
                const saved = state.startsWith('saved:');
                const error = state.startsWith('error:') ? state.slice(6) : '';
                return (
                  <div key={i} className="app-card p-3">
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-xs font-semibold">方案 {i + 1}</span>
                      <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {total} 學分 · {empty} 空堂
                      </span>
                    </div>
                    <ScheduleGrid courses={all} mini />
                    <p className="text-[11px] mt-2 truncate" style={{ color: 'var(--text-muted)' }}>
                      ＋ {combo.map((c) => c.name).join(' · ') || '無新增'}
                    </p>
                    <div className="flex items-center gap-2 mt-2">
                      <button
                        type="button"
                        className={`btn btn-sm flex-1 ${saved ? 'btn-secondary' : 'btn-primary'}`}
                        disabled={saving || saved}
                        onClick={() => saveCombo(comboKey, all, `方案 ${i + 1}`)}
                      >
                        {saving ? '儲存中…' : saved ? '✓ 已儲存' : '儲存此方案'}
                      </button>
                      {saved && payload.my_schedules_url && (
                        <a href={payload.my_schedules_url} className="text-[11px]"
                          style={{ color: 'var(--primary-700)', flexShrink: 0 }}>我的方案 →</a>
                      )}
                    </div>
                    {error && (
                      <p className="text-[11px] mt-1" style={{ color: 'var(--danger-600)' }}>{error}</p>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ═══════════════════════ COMPARE (UC-4) ═══════════════════════
function Metric({ label, value, hint, good, bad }) {
  return (
    <div className="flex items-baseline justify-between text-[13px]">
      <span style={{ color: 'var(--text-muted)' }}>{label}</span>
      <span style={{
        fontWeight: 600,
        color: good ? 'var(--success-500)' : bad ? 'var(--danger-500)' : 'var(--text)',
        fontVariantNumeric: 'tabular-nums',
      }}>
        {value}
        {hint && (
          <span style={{ color: 'var(--text-soft)', fontWeight: 400, marginLeft: 4, fontSize: 11 }}>
            {hint}
          </span>
        )}
      </span>
    </div>
  );
}

function CompareApp() {
  const payload = useMemo(() => _readPayload('compare-payload') || {}, []);
  const lookup = useMemo(() => _buildLookup(payload.all_courses), [payload]);
  const isStacked = useIsNarrow(COMPARE_STACK_QUERY);
  const plans = payload.plans || [];

  return (
    <div style={{ minHeight: '100%', background: 'var(--bg)' }}>
      <div style={{ maxWidth: 1440, margin: '0 auto', padding: isStacked ? '16px' : '24px' }}>
        <div className="flex items-baseline justify-between mb-1">
          <div>
            <a href="/planner/" className="text-xs inline-flex items-center gap-1 mb-1"
              style={{ color: 'var(--text-muted)' }}>← 返回課表編輯</a>
            <h1 className="text-[24px] font-bold tracking-tight">並排比較方案</h1>
          </div>
        </div>
        <p className="text-sm mb-5" style={{ color: 'var(--text-muted)' }}>
          並列檢視方案差異。新加課程綠框、移除紅框。
        </p>

        {!payload.available && (
          <div className="app-card p-5 text-[13.5px]" style={{ color: 'var(--text-muted)' }}>
            尚未登入或沒有可比較的方案 — 先到 <a className="underline" href="/login/"
            style={{ color: 'var(--primary-700)' }}>登入頁</a>，或回到
            <a className="underline" href="/planner/" style={{ color: 'var(--primary-700)' }}>課表編輯</a>
            ，在可行方案組合卡片上按「儲存此方案」。
          </div>
        )}

        {payload.available && plans.length === 0 && (
          <div className="app-card p-5 text-[13.5px]" style={{ color: 'var(--text-muted)' }}>
            <p>尚未儲存任何方案。回到課表編輯，在可行方案組合卡片上按「儲存此方案」，儲存後就能在這裡並排比較。</p>
            <a href="/planner/" className="btn btn-primary btn-sm mt-3"
              style={{ minHeight: 44, display: 'inline-flex', alignItems: 'center' }}>前往課表編輯</a>
          </div>
        )}

        {payload.available && plans.length > 0 && (
          <div style={{ display: 'grid', gap: 16, gridTemplateColumns: isStacked ? '1fr' : `repeat(${Math.max(plans.length, 1)}, 1fr)` }}>
            {plans.map((p) => {
              const courses = (p.course_codes || []).map((code) => lookup[code]).filter(Boolean);
              const addedCodes = p.summary?.added || [];
              const removedCodes = p.summary?.removed || [];
              const accent = p.is_base
                ? 'var(--primary-700)'
                : (p.summary?.conflicts || 0) > 0
                  ? 'var(--danger-500)' : 'var(--accent-500)';
              return (
                <section key={p.id} style={{ minWidth: 0 }}>
                  <header style={{
                    position: 'sticky', top: 0, zIndex: 10,
                    background: 'var(--bg)', paddingBottom: 8, marginBottom: 8,
                    borderBottom: `2px solid ${accent}`,
                  }}>
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="flex items-center gap-2" style={{ flexWrap: 'wrap' }}>
                          <span style={{ width: 8, height: 8, borderRadius: '50%', background: accent }} />
                          <p className="font-semibold text-[15px]"
                            style={{ minWidth: 0, wordBreak: 'keep-all', overflowWrap: 'anywhere' }}>{p.name}</p>
                          {p.is_base && (
                            <span className="badge"
                              style={{ background: 'var(--primary-100)', color: 'var(--primary-700)', whiteSpace: 'nowrap', flexShrink: 0 }}>基準</span>
                          )}
                          {p.summary?.delay_risk && (
                            <span className="badge"
                              style={{ background: 'var(--danger-100)', color: 'var(--danger-600)', whiteSpace: 'nowrap', flexShrink: 0 }}>可能延畢</span>
                          )}
                        </div>
                        <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                          {p.summary?.credits ?? 0} 學分 · {p.summary?.empty ?? 0} 空堂節
                          {(p.summary?.conflicts || 0) > 0 && ` · ${p.summary.conflicts} 處衝堂`}
                        </p>
                      </div>
                    </div>
                  </header>

                  {isStacked ? (
                    <div className="table-scroll">
                      <ScheduleGrid courses={courses} compact narrowLegible
                        addedIds={addedCodes} removedIds={removedCodes} />
                    </div>
                  ) : (
                    <ScheduleGrid courses={courses} compact addedIds={addedCodes} removedIds={removedCodes} />
                  )}

                  <div className="app-card p-3 mt-3 space-y-2.5">
                    <Metric label="總學分" value={p.summary?.credits ?? 0} hint="≥ 16 / ≤ 25" />
                    <Metric label="空堂節數" value={p.summary?.empty ?? 0} />
                    <Metric label="衝堂"
                      value={(p.summary?.conflicts ?? 0) === 0 ? '無' : p.summary.conflicts}
                      good={(p.summary?.conflicts ?? 0) === 0} />
                  </div>

                  <div className="app-card p-3 mt-3">
                    <p className="text-xs font-semibold mb-2" style={{ color: 'var(--text-muted)' }}>各身分別畢業缺額影響</p>
                    {!p.summary?.grad_available ? (
                      <p className="text-[12.5px]" style={{ color: 'var(--text-muted)' }}>
                        尚未設定身分別，無法計算畢業缺額 — 可至
                        <a className="underline" href="/graduation/"
                          style={{ color: 'var(--primary-700)' }}>畢業規劃頁</a>設定。
                      </p>
                    ) : (
                      <ul className="space-y-1.5 text-[13px]">
                        {Object.entries(p.summary.deficits || {}).map(([name, deficit]) => {
                          const delta = (p.summary.deficit_delta || {})[name] || 0;
                          return (
                            <li key={name} className="flex items-baseline justify-between gap-2">
                              <span className="min-w-0 truncate">{name}</span>
                              <span style={{ fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}>
                                {deficit === 0 ? '已達標' : `尚缺 ${deficit} 學分`}
                                {delta !== 0 && (
                                  <span style={{
                                    marginLeft: 4, fontSize: 11,
                                    color: delta < 0 ? 'var(--success-500)' : 'var(--danger-500)',
                                  }}>
                                    （較基準 {delta < 0 ? delta : `+${delta}`}）
                                  </span>
                                )}
                              </span>
                            </li>
                          );
                        })}
                        {Object.keys(p.summary.deficits || {}).length === 0 && (
                          <li style={{ color: 'var(--text-muted)' }}>（無身分別資料）</li>
                        )}
                      </ul>
                    )}
                  </div>

                  <div className="app-card p-3 mt-3">
                    <p className="text-xs font-semibold mb-2" style={{ color: 'var(--text-muted)' }}>與基準差異</p>
                    <ul className="space-y-1.5 text-[13px]">
                      {addedCodes.map((code) => {
                        const c = lookup[code];
                        return (
                          <li key={code} className="flex items-center gap-2">
                            <span style={{ color: 'var(--success-500)' }}>＋</span>
                            <span>{c ? c.name : code}</span>
                          </li>
                        );
                      })}
                      {removedCodes.map((code) => {
                        const c = lookup[code];
                        return (
                          <li key={code} className="flex items-center gap-2">
                            <span style={{ color: 'var(--danger-500)' }}>－</span>
                            <span style={{ textDecoration: 'line-through', color: 'var(--text-muted)' }}>
                              {c ? c.name : code}
                            </span>
                          </li>
                        );
                      })}
                      {addedCodes.length === 0 && removedCodes.length === 0 && (
                        <li style={{ color: 'var(--text-muted)' }}>（無差異）</li>
                      )}
                    </ul>
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

window.PlannerApp = PlannerApp;
window.CompareApp = CompareApp;
