// ============================================================================
// HAND-COMPILED TWIN — DO NOT EDIT IN ISOLATION
//
// This file is the hand-compiled (React.createElement, escaped-CJK) twin of
// static/js/planner-app.jsx. There is NO build script: the pair is kept in
// sync BY HAND. EVERY behavioral change MUST be applied to BOTH files.
//
// This rule has already been violated once: commit fbb1758 added the mobile
// work (useIsNarrow, DayScheduleList, tap-to-remove overlay, narrowLegible)
// to this file only, and commit 77a5d51 (#108) then regenerated this file
// from the stale planner-app.jsx, clobbering all of it (-241 lines).
// tests/apps/planner/test_planner_bundle_sync.py guards a marker set that
// must be present in both files.
// ============================================================================
const { useState, useMemo, useEffect, useRef } = React;
const DAY_LABELS = ["\u4E00", "\u4E8C", "\u4E09", "\u56DB", "\u4E94"];
const PERIOD_LABELS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "A", "B", "C", "D", "E"];
// Detect coarse (touch) pointers once at module load so removal hints match the input method.
const IS_COARSE_POINTER = typeof window.matchMedia === "function" && window.matchMedia("(hover: none) and (pointer: coarse)").matches;
// Narrow-viewport (phone) detection: drives the list-based schedule rendering
// and stacked layouts. Re-evaluates on media-query change so rotating the
// phone (or resizing the window across 768px) re-renders correctly.
const NARROW_VIEWPORT_QUERY = "(max-width: 767px)";
// CompareApp stacks earlier than PlannerApp: portrait tablets (768-1023px)
// cannot fit side-by-side plan columns, so they reuse the phone layout.
const COMPARE_STACK_QUERY = "(max-width: 1023px)";
function useIsNarrow(query = NARROW_VIEWPORT_QUERY) {
  const [isNarrow, setIsNarrow] = useState(
    () => typeof window.matchMedia === "function" && window.matchMedia(query).matches
  );
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const mq = window.matchMedia(query);
    const onChange = () => setIsNarrow(mq.matches);
    if (mq.addEventListener) mq.addEventListener("change", onChange);
    else if (mq.addListener) mq.addListener(onChange);
    return () => {
      if (mq.removeEventListener) mq.removeEventListener("change", onChange);
      else if (mq.removeListener) mq.removeListener(onChange);
    };
  }, [query]);
  return isNarrow;
}
function colorIdx(idx) {
  return idx % 7;
}
function _periodLabel(p) {
  return PERIOD_LABELS[p - 1] || String(p);
}
function _readPayload(id) {
  const el = document.getElementById(id);
  if (!el) return null;
  try {
    return JSON.parse(el.textContent || "{}");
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
  const match = document.cookie.match(new RegExp("(^|; )" + name + "=([^;]+)"));
  return match ? decodeURIComponent(match[2]) : null;
}
// Candidate-pool group model. Merge the server's full group list
// (candidate_groups: id/name/order, INCLUDING empty groups) with the
// buckets payload (candidate_buckets: id/label/candidates, non-empty
// only) into the flat shape the pool renders:
//   {id, label, name, candidates, picked, isGroup}
// isGroup marks a real named group (rename/delete/move-target eligible)
// vs. an orphan deep-link bucket. `prev` carries the previous poolGroups
// so a still-valid `picked` selection survives a re-sync.
function _mergePoolGroups(groups, buckets, prev = []) {
  const bucketById = {};
  (buckets || []).forEach((b) => {
    bucketById[b.id] = b;
  });
  const prevById = {};
  (prev || []).forEach((g) => {
    prevById[g.id] = g;
  });
  const keepPicked = (id, candidates) => {
    const p = prevById[id] && prevById[id].picked;
    return p && candidates.includes(p) ? p : null;
  };
  const out = [];
  const groupIds = /* @__PURE__ */ new Set();
  (groups || []).forEach((grp, i) => {
    groupIds.add(grp.id);
    const b = bucketById[grp.id];
    const candidates = b ? b.candidates || [] : [];
    const name = (grp.name || "").trim();
    const label = b ? b.label : name || `\u5019\u9078\u7D44 ${i + 1}`;
    out.push({
      id: grp.id,
      label,
      name,
      candidates,
      picked: keepPicked(grp.id, candidates),
      isGroup: true
    });
  });
  (buckets || []).forEach((b) => {
    if (groupIds.has(b.id)) return;
    const candidates = b.candidates || [];
    out.push({
      id: b.id,
      label: b.label,
      name: "",
      candidates,
      picked: keepPicked(b.id, candidates),
      isGroup: false
    });
  });
  return out;
}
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
  onRemove
}) {
  const map = useMemo(() => {
    const m = {};
    courses.forEach((c, i) => {
      (c.slots || []).forEach(
        (s) => (s.p || []).forEach((p) => {
          m[`${s.d}:${p}`] = { c, ci: colorIdx(i), idx: i };
        })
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
      if (e.key === "Escape") setSelected(null);
    }
    document.addEventListener("pointerdown", onDocPointerDown);
    document.addEventListener("keydown", onDocKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onDocPointerDown);
      document.removeEventListener("keydown", onDocKeyDown);
    };
  }, [canRemove, selected]);
  const cellH = mini ? 16 : compact ? (narrowLegible ? 34 : 28) : 38;
  const fontSize = mini ? 7 : compact ? (narrowLegible ? 11 : 10.5) : 12;
  // Floating remove button is rendered as an absolutely-positioned overlay
  // child of the grid root (not inside the selected cell) so the root's
  // overflow-hidden cannot clip it on edge rows. It is anchored to the tapped
  // cell's offsets and clamped to stay fully inside the grid.
  const selectedCourse = canRemove && selected ? courses.find((c) => c.code === selected.code) || null : null;
  const showOverlay = Boolean(selectedCourse && selected && selected.anchor);
  const removePending = Boolean(selectedCourse && pendingIds.includes(selectedCourse.code));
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
  return /* @__PURE__ */ React.createElement("div", { ref: rootRef, className: "overflow-hidden", style: {
    display: "grid",
    position: "relative",
    gridTemplateColumns: `${mini ? 18 : compact ? 28 : 36}px repeat(5, 1fr)`,
    gridAutoRows: cellH + "px",
    border: "1px solid var(--border)",
    borderRadius: "var(--radius)",
    background: "var(--bg-elevated)",
    userSelect: "none",
    ...narrowLegible ? { minWidth: 430 } : {}
  } }, /* @__PURE__ */ React.createElement("div", { className: "tsg-cell tsg-cell-header" }), DAY_LABELS.map(
    (d, i) => /* @__PURE__ */ React.createElement("div", { key: i, className: "tsg-cell tsg-cell-header", style: { fontSize: mini ? 8 : 11.5 } }, mini ? d : "\u9031" + d)
  ), PERIOD_LABELS.map((p, pi) => /* @__PURE__ */ React.createElement(React.Fragment, { key: p }, /* @__PURE__ */ React.createElement("div", { className: "tsg-cell tsg-cell-rowhead", style: { fontSize: mini ? 8 : 11 } }, p), DAY_LABELS.map((_, di) => {
    const cellKey = `${di}:${pi + 1}`;
    const cell = map[cellKey];
    const isRemoved = cell && removedIds.includes(cell.c.code);
    const isAdded = cell && addedIds.includes(cell.c.code);
    if (!cell) return /* @__PURE__ */ React.createElement("div", { key: di, className: "tsg-cell", "data-state": "empty", onClick: canRemove ? () => setSelected(null) : undefined });
    const overrideBorder = isRemoved ? "var(--danger-400)" : isAdded ? "var(--success-500)" : null;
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
          anchor: el ? { top: el.offsetTop, left: el.offsetLeft, width: el.offsetWidth, height: el.offsetHeight } : null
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
    return /* @__PURE__ */ React.createElement(
      "div",
      {
        key: di,
        className: `tsg-cell course-c${cell.ci}`,
        "data-state": "filled",
        onClick: activateCell,
        // Right-click selects the block and surfaces the floating 移除
        // button; it does NOT remove. A two-finger trackpad tap is far
        // too easy to fire by accident for an irreversible 退選.
        onContextMenu: (e) => {
          e.preventDefault();
          activateCell(e);
        },
        title: cell.c.annotation || void 0,
        ...interactive ? {
          // While this cell anchors the floating remove <button>, drop its own
          // role="button" to avoid a nested-interactive ARIA violation.
          role: isAnchor ? undefined : "button",
          tabIndex: 0,
          "aria-label": cell.c.name,
          onKeyDown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              activateCell(e);
            } else if (e.key === "Delete") {
              // Delete keeps the keyboard removal path (the floating
              // 移除 button sits after 40 cells in tab order), but the
              // confirmation in onRemove still has to be cleared.
              // Backspace is deliberately NOT bound: users press it
              // reflexively to go back, and a 退選 cannot be undone.
              e.preventDefault();
              removeCell();
            }
          }
        } : {},
        style: {
          margin: "-0.5px",
          cursor: interactive ? "pointer" : "default",
          position: "relative",
          ...overrideBorder ? { border: `1px solid ${overrideBorder}` } : {},
          outline: isAdded ? "1.5px solid var(--success-500)" : isRemoved ? "1.5px solid var(--danger-400)" : isSelected ? "2px solid var(--primary-700)" : "none",
          outlineOffset: "-1.5px"
        }
      },
      /* @__PURE__ */ React.createElement("div", { style: {
        position: "absolute",
        inset: 0,
        padding: mini ? 1 : 3,
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        alignItems: "center",
        fontSize,
        fontWeight: 600,
        textAlign: "center",
        lineHeight: 1.1,
        textDecoration: isRemoved ? "line-through" : "none",
        opacity: isRemoved ? 0.6 : 1
      } }, narrowLegible ? /* @__PURE__ */ React.createElement("span", { style: {
        display: "-webkit-box",
        WebkitBoxOrient: "vertical",
        WebkitLineClamp: 2,
        overflow: "hidden",
        maxWidth: "100%"
      } }, cell.c.name) : cell.c.name, !mini && !compact && /* @__PURE__ */ React.createElement("span", { style: { fontWeight: 400, opacity: 0.7, fontSize: 9.5 } }, cell.c.code))
    );
  }))), showOverlay && /* @__PURE__ */ React.createElement(
    "button",
    {
      type: "button",
      "aria-label": `\u79FB\u9664 ${selectedCourse.name}`,
      disabled: removePending,
      onClick: (e) => {
        e.stopPropagation();
        setSelected(null);
        onRemove?.(selectedCourse);
      },
      style: {
        position: "absolute",
        top: overlayTop,
        left: overlayLeft,
        transform: "translate(-50%, -50%)",
        zIndex: 40,
        minWidth: 64,
        minHeight: 40,
        padding: "0 12px",
        border: "1px solid var(--danger-400)",
        borderRadius: "var(--radius)",
        background: "var(--danger-600)",
        color: "#fff",
        fontSize: 12,
        fontWeight: 600,
        cursor: removePending ? "wait" : "pointer",
        opacity: removePending ? 0.6 : 1,
        boxShadow: "0 2px 8px rgba(0,0,0,.25)"
      }
    },
    removePending ? "\u79FB\u9664\u4E2D\u2026" : "\u79FB\u9664"
  ));
}
function CandidateChip({
  course,
  status,
  onToggle,
  onEnroll,
  enrollState,
  onRemove,
  removeState,
  moveTargets,
  onMove,
  moveState
}) {
  const conflict = status === "conflict";
  const selected = status === "selected";
  const enrolling = enrollState === "saving";
  const enrollError = enrollState && enrollState.startsWith("error:") ? enrollState.slice(6) : "";
  const removing = removeState === "saving";
  const removeError = removeState && removeState.startsWith("error:") ? removeState.slice(6) : "";
  const moving = moveState === "saving";
  const moveError = moveState && moveState.startsWith("error:") ? moveState.slice(6) : "";
  // ~28px square suits mouse pointers; coarse (touch) pointers get a
  // >= 40px effective target so the X is comfortably tappable.
  const removeSize = IS_COARSE_POINTER ? 40 : 28;
  return /* @__PURE__ */ React.createElement(
    "div",
    {
      onClick: () => onToggle?.(course),
      role: "button",
      tabIndex: 0,
      "aria-pressed": selected,
      "aria-disabled": conflict,
      onKeyDown: (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onToggle?.(course);
        }
      },
      style: {
        background: selected ? "var(--primary-700)" : conflict ? "var(--danger-50)" : "var(--bg-elevated)",
        color: selected ? "#fff" : conflict ? "var(--danger-700)" : "var(--text)",
        border: `1px solid ${selected ? "var(--primary-700)" : conflict ? "var(--danger-400)" : "var(--border)"}`,
        borderRadius: "var(--radius)",
        padding: "8px 10px",
        cursor: "pointer",
        fontSize: 13,
        display: "flex",
        alignItems: "center",
        gap: 8,
        transition: "all .12s"
      }
    },
    /* @__PURE__ */ React.createElement("div", { className: "flex-1 min-w-0" }, /* @__PURE__ */ React.createElement("p", { style: { fontWeight: 600, fontSize: 13 }, title: course.annotation || void 0 }, course.name), /* @__PURE__ */ React.createElement("p", { style: { fontSize: 11, opacity: 0.75, fontFamily: "var(--font-mono)" } }, course.teacher, " \xB7 ", course.credits, " \u5B78\u5206 \xB7 ", course.code), enrollError && /* @__PURE__ */ React.createElement("p", { style: { fontSize: 10.5, color: selected ? "#fff" : "var(--danger-600)" } }, enrollError), removeError && /* @__PURE__ */ React.createElement("p", { style: { fontSize: 10.5, color: selected ? "#fff" : "var(--danger-600)" } }, removeError), moveError && /* @__PURE__ */ React.createElement("p", { style: { fontSize: 10.5, color: selected ? "#fff" : "var(--danger-600)" } }, moveError)),
    onMove && moveTargets && moveTargets.length > 0 && /* @__PURE__ */ React.createElement(
      "select",
      {
        "aria-label": "\u79FB\u5230\u5176\u4ED6\u7D44",
        title: "\u79FB\u5230\u53E6\u4E00\u7D44\uFF08\u8868\u9054\u4E8C\u9078\u4E00\u66FF\u4EE3\uFF09",
        value: "",
        disabled: moving,
        onClick: (e) => e.stopPropagation(),
        onKeyDown: (e) => e.stopPropagation(),
        onChange: (e) => {
          const t = e.target.value;
          if (t) onMove(course, t);
        },
        style: {
          flexShrink: 0,
          maxWidth: 96,
          fontSize: 11,
          padding: "4px 6px",
          borderRadius: "var(--radius)",
          border: "1px solid currentColor",
          background: "transparent",
          color: "inherit",
          cursor: moving ? "wait" : "pointer",
          opacity: moving ? 0.5 : 0.85
        }
      },
      /* @__PURE__ */ React.createElement("option", { value: "" }, moving ? "\u79FB\u52D5\u4E2D\u2026" : "\u79FB\u5230\u2026"),
      moveTargets.map((t) => /* @__PURE__ */ React.createElement("option", { key: t.id, value: t.id }, t.label))
    ),
    conflict && /* @__PURE__ */ React.createElement("span", { className: "badge badge-conflict", style: { flexShrink: 0 } }, "\u885D\u5802"),
    !conflict && onEnroll && /* @__PURE__ */ React.createElement(
      "button",
      {
        type: "button",
        disabled: enrolling,
        title: "\u76F4\u63A5\u52A0\u5165\u672C\u5B78\u671F\u5DF2\u9078\u8AB2\u7A0B",
        onClick: (e) => {
          e.stopPropagation();
          onEnroll(course);
        },
        style: {
          flexShrink: 0,
          fontSize: 11,
          padding: "4px 8px",
          borderRadius: "var(--radius)",
          cursor: enrolling ? "wait" : "pointer",
          border: "1px solid currentColor",
          background: "transparent",
          color: "inherit",
          opacity: 0.9
        }
      },
      enrolling ? "\u9078\u8AB2\u4E2D\u2026" : "\u76F4\u63A5\u9078\u8AB2"
    ),
    selected && /* @__PURE__ */ React.createElement("span", { style: { fontSize: 11, opacity: 0.85 } }, "\u2713"),
    onRemove && /* @__PURE__ */ React.createElement(
      "button",
      {
        type: "button",
        "aria-label": "\u79FB\u9664\u5019\u9078",
        title: "\u5F9E\u5019\u9078\u6C60\u79FB\u9664",
        disabled: removing,
        onClick: (e) => {
          e.stopPropagation();
          onRemove(course);
        },
        onKeyDown: (e) => e.stopPropagation(),
        style: {
          flexShrink: 0,
          width: removeSize,
          height: removeSize,
          padding: 0,
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          border: "1px solid currentColor",
          borderRadius: "var(--radius)",
          background: "transparent",
          color: "inherit",
          opacity: removing ? 0.45 : 0.75,
          fontSize: 13,
          lineHeight: 1,
          cursor: removing ? "wait" : "pointer"
        }
      },
      "\u2715"
    )
  );
}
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
          end: periods[periods.length - 1]
        });
      });
    });
    byDay.forEach((rows) => rows.sort((a, b) => a.start - b.start));
    return byDay;
  }, [courses]);
  return /* @__PURE__ */ React.createElement("div", { style: { display: "flex", flexDirection: "column", gap: 8 } }, days.map((rows, di) => /* @__PURE__ */ React.createElement("div", { key: di, className: "app-card p-3" }, /* @__PURE__ */ React.createElement("p", { style: { fontSize: 12.5, fontWeight: 600, marginBottom: rows.length ? 4 : 2 } }, "\u9031" + DAY_LABELS[di]), rows.length === 0 ? /* @__PURE__ */ React.createElement("p", { style: { fontSize: 12, color: "var(--text-muted)" } }, "\u7121\u8AB2\u7A0B") : rows.map((row, ri) => {
    const pending = pendingIds.includes(row.course.code);
    return /* @__PURE__ */ React.createElement(
    "div",
    {
      key: `${row.course.code}:${row.start}`,
      style: {
        display: "flex",
        alignItems: "center",
        gap: 10,
        minHeight: 44,
        padding: "4px 0",
        borderTop: ri === 0 ? "none" : "1px solid var(--border)"
      }
    },
    /* @__PURE__ */ React.createElement("span", { style: {
      flexShrink: 0,
      minWidth: 56,
      fontSize: 11,
      fontFamily: "var(--font-mono)",
      color: "var(--text-muted)"
    } }, row.start === row.end ? `\u7B2C${_periodLabel(row.start)}\u7BC0` : `\u7B2C${_periodLabel(row.start)}-${_periodLabel(row.end)}\u7BC0`),
    /* @__PURE__ */ React.createElement("div", { className: "flex-1 min-w-0" }, /* @__PURE__ */ React.createElement("p", { className: "u-clamp-2", style: { fontSize: 13, fontWeight: 600, lineHeight: 1.25 } }, row.course.name), /* @__PURE__ */ React.createElement("p", { style: { fontSize: 10.5, color: "var(--text-muted)", fontFamily: "var(--font-mono)" } }, row.course.code)),
    onRemove && /* @__PURE__ */ React.createElement(
      "button",
      {
        type: "button",
        "aria-label": `\u79FB\u9664 ${row.course.name}`,
        disabled: pending,
        onClick: () => onRemove(row.course),
        style: {
          flexShrink: 0,
          minHeight: 40,
          minWidth: 56,
          padding: "0 10px",
          border: "1px solid var(--danger-400)",
          borderRadius: "var(--radius)",
          background: "transparent",
          color: "var(--danger-600)",
          fontSize: 12,
          fontWeight: 600,
          opacity: pending ? 0.5 : 1,
          cursor: pending ? "wait" : "pointer"
        }
      },
      pending ? "\u79FB\u9664\u4E2D\u2026" : "\u79FB\u9664"
    )
  );
  }))));
}
// Monotonically increasing ticket for candidate-remove requests. Two quick
// removals can resolve out of order on the network; without the ticket the
// stale buckets response would be applied last and visually resurrect a
// chip the later request already removed. Module-level is fine because
// PlannerApp mounts once per page.
let removeRequestSeq = 0;
// Shared POST for the candidate-group CRUD endpoints. Form-encoded body
// (the server reads request.POST) + X-CSRFToken + Accept: application/json
// so the view takes its JSON branch. Resolves to {ok, status, data}.
function _postCandidateGroup(url, params) {
  return fetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "X-CSRFToken": _getCookie("csrftoken") || "",
      Accept: "application/json"
    },
    body: new URLSearchParams(params).toString()
  }).then((r) => r.json().then((data) => ({ ok: r.ok, status: r.status, data })));
}
// Inline-renamable group heading. Click the label to edit; Enter or blur
// commits a rename (skipped when unchanged), Escape cancels. Only real
// groups (isGroup) are editable; an orphan bucket renders a static label.
function GroupHeader({ group, state, onRename }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(group.name || "");
  const doneRef = useRef(false);
  const saving = state === "saving";
  const error = state && state.startsWith("error:") ? state.slice(6) : "";
  const begin = () => {
    if (!group.isGroup || saving) return;
    doneRef.current = false;
    setDraft(group.name || "");
    setEditing(true);
  };
  const commit = () => {
    if (doneRef.current) return;
    doneRef.current = true;
    setEditing(false);
    const next = draft.trim();
    if (next !== (group.name || "")) onRename(group.id, next);
  };
  const cancel = () => {
    doneRef.current = true;
    setEditing(false);
  };
  return /* @__PURE__ */ React.createElement(
    "div",
    { className: "min-w-0 flex-1" },
    editing ? /* @__PURE__ */ React.createElement("input", {
      autoFocus: true,
      value: draft,
      placeholder: "\u7D44\u5225\u540D\u7A31",
      onClick: (e) => e.stopPropagation(),
      onChange: (e) => setDraft(e.target.value),
      onBlur: commit,
      onKeyDown: (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          commit();
        } else if (e.key === "Escape") {
          e.preventDefault();
          cancel();
        }
      },
      style: {
        width: "100%",
        fontSize: 12,
        fontWeight: 600,
        padding: "2px 6px",
        color: "var(--text)",
        border: "1px solid var(--primary-700)",
        borderRadius: "var(--radius)",
        background: "var(--bg-elevated)"
      }
    }) : /* @__PURE__ */ React.createElement(
      "button",
      {
        type: "button",
        onClick: begin,
        title: group.isGroup ? "\u9EDE\u4E00\u4E0B\u6539\u540D" : void 0,
        disabled: saving || !group.isGroup,
        className: "truncate",
        style: {
          display: "block",
          maxWidth: "100%",
          textAlign: "left",
          fontSize: 12,
          fontWeight: 600,
          color: "var(--text-muted)",
          background: "transparent",
          border: "none",
          padding: 0,
          cursor: group.isGroup ? "text" : "default",
          opacity: saving ? 0.6 : 1
        }
      },
      saving ? "\u5132\u5B58\u4E2D\u2026" : group.label
    ),
    error && /* @__PURE__ */ React.createElement("p", { style: { fontSize: 10.5, color: "var(--danger-600)", marginTop: 2 } }, error)
  );
}
function PlannerApp() {
  const payload = useMemo(() => _readPayload("planner-payload") || {}, []);
  const lookup = useMemo(() => _buildLookup(payload.all_courses), [payload]);
  const isNarrow = useIsNarrow();
  const [addedCodes, setAddedCodes] = useState(payload.enrolled_codes || []);
  const [poolGroups, setPoolGroups] = useState(
    () => _mergePoolGroups(payload.candidate_groups, payload.candidate_buckets, [])
  );
  const [saveStates, setSaveStates] = useState({});
  const [enrollStates, setEnrollStates] = useState({});
  // Candidate-pool removal per-chip state, keyed by `${bucketId}:${code}`.
  // Values: 'saving' | 'error:<message>'.
  const [removeStates, setRemoveStates] = useState({});
  // 從課表移除 (退選) per-course state, keyed by course code. Values:
  // 'saving' | 'error:<message>'. Removal is a real server transition, so
  // the grid disables the control while it is in flight and surfaces a
  // failure instead of pretending the course is gone.
  const [dropStates, setDropStates] = useState({});
  const [createState, setCreateState] = useState("");
  const [renameStates, setRenameStates] = useState({});
  const [deleteStates, setDeleteStates] = useState({});
  const [moveStates, setMoveStates] = useState({});
  function enrollCourse(course) {
    if (!payload.enroll_url) return;
    setEnrollStates((s) => ({ ...s, [course.code]: "saving" }));
    fetch(payload.enroll_url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": _getCookie("csrftoken") || ""
      },
      body: JSON.stringify({ course_code: course.code })
    }).then((r) => r.json().then((data) => ({ ok: r.ok, data }))).then(({ ok, data }) => {
      if (ok && data.ok) {
        setEnrollStates((s) => ({ ...s, [course.code]: "" }));
        setAddedCodes((codes) => codes.includes(course.code) ? codes : [...codes, course.code]);
        // The server takes the course out of the candidate pool on a
        // successful 選課 and echoes the fresh pool back, so the chip
        // disappears for real (not just from the render) and the group's
        // 選 1 / N count follows without a reload.
        if (data.groups || data.buckets) {
          setPoolGroups((prev) => _mergePoolGroups(data.groups, data.buckets, prev));
        }
      } else {
        setEnrollStates((s) => ({
          ...s,
          [course.code]: "error:" + (data.error || "\u9078\u8AB2\u5931\u6557")
        }));
      }
    }).catch(() => {
      setEnrollStates((s) => ({
        ...s,
        [course.code]: "error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21"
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
    setRemoveStates((s) => ({ ...s, [stateKey]: "saving" }));
    fetch("/planner/candidates/remove/", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-CSRFToken": _getCookie("csrftoken") || "",
        Accept: "application/json"
      },
      body: new URLSearchParams({ course_code: course.code, bucket: groupId }).toString()
    }).then((r) => r.json().then((data) => ({ ok: r.ok, data }))).then(({ ok, data }) => {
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
        // Remove now returns the full {groups, buckets} (problem B): rebuild
        // via _mergePoolGroups like the group-CRUD path so a user-created
        // empty group that this removal didn't drain survives as an empty
        // column instead of vanishing until reload. Live picks carry forward.
        setPoolGroups((prev) => _mergePoolGroups(data.groups, data.buckets, prev));
      } else {
        setRemoveStates((s) => ({
          ...s,
          [stateKey]: "error:" + (data.reason === "anonymous" ? "\u8ACB\u5148\u767B\u5165" : data.error || "\u79FB\u9664\u5931\u6557\uFF0C\u8ACB\u91CD\u8A66")
        }));
      }
    }).catch(() => {
      setRemoveStates((s) => ({ ...s, [stateKey]: "error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21" }));
    });
  }
  function syncPoolFromGroupResponse(data) {
    setPoolGroups((prev) => _mergePoolGroups(data.groups, data.buckets, prev));
  }
  function createGroup() {
    setCreateState("saving");
    _postCandidateGroup("/planner/candidates/group/create/", { name: "" }).then(({ ok, data }) => {
      if (ok && data.ok) {
        setCreateState("");
        syncPoolFromGroupResponse(data);
      } else {
        setCreateState("error:" + (data.reason === "anonymous" ? "\u8ACB\u5148\u767B\u5165" : data.error || "\u65B0\u589E\u7D44\u5931\u6557"));
      }
    }).catch(() => setCreateState("error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21"));
  }
  function renameGroup(groupId, name) {
    setRenameStates((s) => ({ ...s, [groupId]: "saving" }));
    _postCandidateGroup("/planner/candidates/group/rename/", { group_id: groupId, name }).then(({ ok, data }) => {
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
          [groupId]: "error:" + (data.reason === "anonymous" ? "\u8ACB\u5148\u767B\u5165" : data.error || "\u6539\u540D\u5931\u6557\uFF0C\u8ACB\u91CD\u8A66")
        }));
      }
    }).catch(() => setRenameStates((s) => ({ ...s, [groupId]: "error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21" })));
  }
  function splitGroup(groupId) {
    setDeleteStates((s) => ({ ...s, [groupId]: "saving" }));
    _postCandidateGroup("/planner/candidates/group/delete/", { group_id: groupId }).then(({ ok, data }) => {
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
          [groupId]: "error:" + (data.reason === "anonymous" ? "\u8ACB\u5148\u767B\u5165" : data.error || "\u62C6\u7D44\u5931\u6557\uFF0C\u8ACB\u91CD\u8A66")
        }));
      }
    }).catch(() => setDeleteStates((s) => ({ ...s, [groupId]: "error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21" })));
  }
  function moveCourseToGroup(code, targetGroupId) {
    setMoveStates((s) => ({ ...s, [code]: "saving" }));
    _postCandidateGroup("/planner/candidates/group/move/", {
      code,
      target_group_id: targetGroupId
    }).then(({ ok, status, data }) => {
      if (ok && data.ok) {
        setMoveStates((s) => {
          const next = { ...s };
          delete next[code];
          return next;
        });
        syncPoolFromGroupResponse(data);
      } else {
        const msg = status === 409 ? data.error || "\u76EE\u6A19\u7D44\u5DF2\u6EFF\uFF0C\u7121\u6CD5\u518D\u52A0\u5165" : data.reason === "anonymous" ? "\u8ACB\u5148\u767B\u5165" : data.error || "\u79FB\u52D5\u5931\u6557\uFF0C\u8ACB\u91CD\u8A66";
        setMoveStates((s) => ({ ...s, [code]: "error:" + msg }));
      }
    }).catch(() => setMoveStates((s) => ({ ...s, [code]: "error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21" })));
  }
  function saveCombo(comboKey, courses, name) {
    if (!payload.save_version_url) return;
    setSaveStates((s) => ({ ...s, [comboKey]: "saving" }));
    fetch(payload.save_version_url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": _getCookie("csrftoken") || ""
      },
      body: JSON.stringify({ name, course_codes: courses.map((c) => c.code) })
    }).then((r) => r.json().then((data) => ({ ok: r.ok, data }))).then(({ ok, data }) => {
      if (ok && data.ok) {
        setSaveStates((s) => ({ ...s, [comboKey]: "saved:" + data.version_id }));
      } else {
        setSaveStates((s) => ({ ...s, [comboKey]: "error:" + (data.error || "\u5132\u5B58\u5931\u6557") }));
      }
    }).catch(() => {
      setSaveStates((s) => ({ ...s, [comboKey]: "error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21" }));
    });
  }
  const added = useMemo(
    () => addedCodes.map((code) => lookup[code]).filter(Boolean),
    [addedCodes, lookup]
  );
  function toggleCandidate(groupId, courseCode) {
    setPoolGroups(
      (gs) => gs.map(
        (g) => g.id === groupId ? { ...g, picked: g.picked === courseCode ? null : courseCode } : g
      )
    );
  }
  // 移除 on the schedule is a real 退選: POST planner:drop, which flips this
  // term's enrollment row to DROPPED. The old handler only filtered client
  // state, so the course came back on the next load and kept counting in
  // my-schedules, the credit total, the conflict checks and the graduation
  // math. The new schedule comes from the response — never an optimistic
  // filter — and a failure stays visible next to the grid.
  function removeFromAdded(c) {
    if (!payload.drop_url || dropStates[c.code] === "saving") return;
    // Single confirmation gate for every removal affordance: the floating
    // 移除 button, the phone day-list button and the Delete key all land
    // here. The drop is irreversible in practice — the freed seat can be
    // taken immediately and re-enrolling then returns 409 名額已滿 — so the
    // prompt names the course to separate a misclick from an intention.
    // window.confirm is the idiom already used for the graduation
    // identity-removal forms.
    const confirmed = window.confirm(
      `\u78BA\u5B9A\u8981\u9000\u9078\u300C${c.name}\u300D\uFF08${c.code}\uFF09\uFF1F\n` + "\u6B64\u64CD\u4F5C\u6703\u7ACB\u5373\u91CB\u51FA\u540D\u984D\uFF0C\u82E5\u540D\u984D\u88AB\u4ED6\u4EBA\u88DC\u8D70\u5C31\u7121\u6CD5\u52A0\u56DE\u3002"
    );
    if (!confirmed) return;
    setDropStates((s) => ({ ...s, [c.code]: "saving" }));
    fetch(payload.drop_url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": _getCookie("csrftoken") || ""
      },
      body: JSON.stringify({ course_code: c.code })
    }).then((r) => r.json().then((data) => ({ ok: r.ok, data }))).then(({ ok, data }) => {
      if (ok && data.ok) {
        setDropStates((s) => {
          const next = { ...s };
          delete next[c.code];
          return next;
        });
        // Only adopt a schedule the server actually sent. `|| []` would
        // turn a response missing the key into "you have no courses" and
        // blank the whole grid; keeping the previous state makes that
        // failure inert instead.
        if (Array.isArray(data.enrolled_codes)) {
          setAddedCodes(data.enrolled_codes);
        }
      } else {
        setDropStates((s) => ({
          ...s,
          [c.code]: "error:" + (data.error || "\u9000\u9078\u5931\u6557\uFF0C\u8ACB\u91CD\u8A66")
        }));
      }
    }).catch(() => {
      setDropStates((s) => ({
        ...s,
        [c.code]: "error:\u9023\u7DDA\u5931\u6557\uFF0C\u8ACB\u518D\u8A66\u4E00\u6B21"
      }));
    });
  }
  const droppingCodes = useMemo(
    () => Object.keys(dropStates).filter((code) => dropStates[code] === "saving"),
    [dropStates]
  );
  const dropErrors = useMemo(
    () => Object.entries(dropStates).filter(([, state]) => state.startsWith("error:")).map(([code, state]) => ({ code, message: state.slice(6) })),
    [dropStates]
  );
  // Enrolled codes are dropped from the combination SOURCE, not just from
  // the chip render: a candidate already on the schedule conflicts with its
  // own enrolled copy, which rejected every combination and emptied the
  // whole 可行方案組合 section. The server keeps the two sets disjoint on
  // enroll; this filter makes a stale pool unable to resurrect the bug.
  const combos = useMemo(() => {
    if (poolGroups.length === 0) return [];
    const variations = poolGroups.map(
      (g) => (g.candidates || []).filter((code) => !addedCodes.includes(code)).map((code) => lookup[code]).filter(Boolean)
    );
    let combos2 = [[]];
    variations.forEach((opts) => {
      if (opts.length === 0) return;
      combos2 = combos2.flatMap((prev) => opts.map((o) => [...prev, o]));
    });
    const valid = combos2.filter((combo) => {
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
  return /* @__PURE__ */ React.createElement("div", { style: { minHeight: "100%", background: "var(--bg)" } }, /* @__PURE__ */ React.createElement("div", { style: { maxWidth: 1280, margin: "0 auto", padding: isNarrow ? "16px" : "24px" } }, /* @__PURE__ */ React.createElement("div", { className: "flex items-baseline justify-between mb-1" }, /* @__PURE__ */ React.createElement("h1", { className: "text-[24px] font-bold tracking-tight" }, "\u8AB2\u8868\u7DE8\u8F2F"), payload.student?.name && /* @__PURE__ */ React.createElement("span", { className: "text-xs", style: { color: "var(--text-muted)" } }, payload.student.name)), /* @__PURE__ */ React.createElement("p", { className: "text-sm mb-5", style: { color: "var(--text-muted)" } }, "\u5DE6\u5074\u662F\u5DF2\u52A0\u5165\u7684\u8AB2\u7A0B\uFF0C\u53F3\u5074\u662F\u5019\u9078\u6C60\u3002\u6BCF\u500B\u6642\u6BB5\u6311\u4E00\u9580\u5019\u9078\uFF0C\u81EA\u52D5\u6392\u5217\u7D44\u5408\u4E0D\u885D\u5802\u65B9\u6848\u3002"), !payload.available && /* @__PURE__ */ React.createElement("div", { className: "app-card p-5 text-[13.5px]", style: { color: "var(--text-muted)" } }, "\u5C1A\u672A\u767B\u5165\u5B78\u751F\u5E33\u865F \u2014 \u8ACB\u5F9E ", /* @__PURE__ */ React.createElement("a", { className: "underline", href: "/login/", style: { color: "var(--primary-700)" } }, "\u767B\u5165\u9801"), "\u767B\u5165\u5F8C\u518D\u56DE\u5230\u9019\u500B\u9801\u9762\u3002"), payload.available && /* @__PURE__ */ React.createElement("div", { style: { display: "grid", gap: 20, gridTemplateColumns: isNarrow ? "1fr" : "1.2fr 1fr" } }, /* @__PURE__ */ React.createElement("div", { className: "space-y-3" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("p", { className: "text-sm font-semibold" }, "\u6211\u7684\u8AB2\u8868"), /* @__PURE__ */ React.createElement("p", { className: "text-xs", style: { color: "var(--text-muted)" } }, "\u5DF2\u52A0\u5165 ", added.length, " \u9580 \xB7 ", totalCredits, " \u5B78\u5206"))), isNarrow ? /* @__PURE__ */ React.createElement(DayScheduleList, { courses: added, onRemove: removeFromAdded, pendingIds: droppingCodes }) : /* @__PURE__ */ React.createElement(ScheduleGrid, { courses: added, onRemove: removeFromAdded, pendingIds: droppingCodes }), /* @__PURE__ */ React.createElement("p", { className: "text-[11px]", style: { color: "var(--text-soft)" } }, isNarrow ? "\u6309\u5404\u5217\u53F3\u5074\u7684\u300C\u79FB\u9664\u300D\u53EF\u9000\u9078\u8A72\u8AB2\u7A0B\uFF0C\u9001\u51FA\u524D\u6703\u518D\u78BA\u8A8D\u4E00\u6B21" : IS_COARSE_POINTER ? "\u9EDE\u9078\u8AB2\u7A0B\u5F8C\u6309\u300C\u79FB\u9664\u300D\u53EF\u9000\u9078\u8A72\u8AB2\u7A0B\uFF0C\u9001\u51FA\u524D\u6703\u518D\u78BA\u8A8D\u4E00\u6B21" : "\u9EDE\u9078\u6216\u53F3\u9375\u8AB2\u7A0B\u65B9\u584A\u5F8C\u6309\u300C\u79FB\u9664\u300D\u53EF\u9000\u9078\uFF08\u9078\u53D6\u5F8C\u6309 Delete \u4EA6\u53EF\uFF09\uFF0C\u9001\u51FA\u524D\u6703\u518D\u78BA\u8A8D\u4E00\u6B21"), dropErrors.map((e) => /* @__PURE__ */ React.createElement("p", { key: e.code, className: "text-[11px]", style: { color: "var(--danger-600)" } }, e.code, "\uFF1A", e.message))), /* @__PURE__ */ React.createElement(
      "div",
      { className: "space-y-3" },
      /* @__PURE__ */ React.createElement(
        "div",
        { className: "flex items-center justify-between gap-2" },
        /* @__PURE__ */ React.createElement("p", { className: "text-sm font-semibold" }, "\u5019\u9078\u6C60"),
        /* @__PURE__ */ React.createElement(
          "button",
          {
            type: "button",
            className: "btn btn-secondary btn-sm",
            disabled: createState === "saving",
            onClick: createGroup,
            title: "\u65B0\u589E\u4E00\u500B\u7A7A\u7684\u5019\u9078\u7D44\uFF0C\u7A0D\u5F8C\u628A\u8AB2\u79FB\u9032\u4F86",
            style: { fontSize: 12, flexShrink: 0 }
          },
          createState === "saving" ? "\u65B0\u589E\u4E2D\u2026" : "\uFF0B \u65B0\u589E\u7D44"
        )
      ),
      createState.startsWith("error:") && /* @__PURE__ */ React.createElement("p", { className: "text-[11px]", style: { color: "var(--danger-600)" } }, createState.slice(6)),
      payload.candidate_pool_full && /* @__PURE__ */ React.createElement("p", { className: "text-[11px]", style: { color: "var(--danger-600)" } }, "\u5019\u9078\u6C60\u5DF2\u9054\u4E0A\u9650\uFF0C\u90E8\u5206\u5EFA\u8B70\u672A\u52A0\u5165"),
      poolGroups.length === 0 ? /* @__PURE__ */ React.createElement("div", { className: "app-card p-4 text-[12.5px]", style: { color: "var(--text-muted)" } }, "\u5019\u9078\u6C60\u662F\u7A7A\u7684 \u2014 \u7528\u4E0A\u65B9\u6392\u8AB2\u5DE5\u5177\u7684 \u300C", /* @__PURE__ */ React.createElement("a", { className: "underline", href: "/planner/batch-add/", style: { color: "var(--primary-700)" } }, "\u6279\u6B21\u52A0\u5165"), "\u300D\u6311\u8AB2\u52A0\u5165\uFF0C \u6216\u5230\u300C", /* @__PURE__ */ React.createElement("a", { className: "underline", href: "/planner/empty-slots/", style: { color: "var(--primary-700)" } }, "\u7A7A\u5802\u63A8\u85A6"), "\u300D\u770B\u54EA\u4E9B\u8AB2\u585E\u5F97\u9032\u4F60\u7684\u7A7A\u5802\u3002") : /* @__PURE__ */ React.createElement("div", { className: "space-y-3" }, poolGroups.map((g) => {
        // A candidate already on the schedule (e.g. just direct-enrolled) is
        // no longer a candidate — it lives on the left grid now. The server
        // drops it from the pool on enrollment; this guard keeps a stale pool
        // from showing it, and the 選 1 / N count follows what is rendered.
        const visible = (g.candidates || []).filter((cid) => !addedCodes.includes(cid));
        const moveTargets = poolGroups.filter((x) => x.isGroup && x.id !== g.id).map((x) => ({ id: x.id, label: x.label }));
        return /* @__PURE__ */ React.createElement(
          "div",
          { key: g.id, className: "app-card p-3" },
          /* @__PURE__ */ React.createElement(
            "div",
            { className: "flex items-center justify-between gap-2 mb-2" },
            /* @__PURE__ */ React.createElement(GroupHeader, { group: g, state: renameStates[g.id] || "", onRename: renameGroup }),
            /* @__PURE__ */ React.createElement("span", { className: "text-[11px]", style: { color: "var(--text-soft)", flexShrink: 0 } }, "\u9078 1 / ", visible.length)
          ),
          visible.length === 0 ? /* @__PURE__ */ React.createElement("p", { style: { fontSize: 11.5, color: "var(--text-muted)" } }, "\u7A7A\u7D44\uFF0C\u7528\u5176\u4ED6\u8AB2\u5361\u7684\u300C\u79FB\u5230\u300D\u628A\u8AB2\u79FB\u9032\u4F86") : /* @__PURE__ */ React.createElement("div", { className: "space-y-2" }, visible.map((cid) => {
            const c = lookup[cid];
            if (!c) return null;
            const conflict = added.some((a) => _isConflict(a, c));
            const status = g.picked === cid ? "selected" : conflict ? "conflict" : "default";
            return /* @__PURE__ */ React.createElement(CandidateChip, {
              key: cid,
              course: c,
              status,
              onToggle: () => !conflict && toggleCandidate(g.id, cid),
              onEnroll: enrollCourse,
              enrollState: enrollStates[cid] || "",
              onRemove: (course) => removeCandidate(g.id, course),
              removeState: removeStates[`${g.id}:${cid}`] || "",
              moveTargets,
              onMove: (course, targetId) => moveCourseToGroup(course.code, targetId),
              moveState: moveStates[cid] || ""
            });
          })),
          g.isGroup && visible.length > 1 && /* @__PURE__ */ React.createElement(
            "div",
            { style: { marginTop: 8 } },
            /* @__PURE__ */ React.createElement(
              "button",
              {
                type: "button",
                className: "btn btn-secondary btn-sm",
                disabled: deleteStates[g.id] === "saving",
                onClick: () => splitGroup(g.id),
                title: "\u628A\u9019\u7D44\u6BCF\u9580\u8AB2\u62C6\u6210\u5404\u81EA\u7368\u7ACB\u7684\u4E00\u7D44",
                style: { fontSize: 11 }
              },
              deleteStates[g.id] === "saving" ? "\u8655\u7406\u4E2D\u2026" : "\u62C6\u6210\u7368\u7ACB\u7D44"
            ),
            deleteStates[g.id] && deleteStates[g.id].startsWith("error:") && /* @__PURE__ */ React.createElement("p", { style: { fontSize: 10.5, color: "var(--danger-600)", marginTop: 4 } }, deleteStates[g.id].slice(6))
          )
        );
      }))
    )), payload.available && combos.length > 0 && /* @__PURE__ */ React.createElement("div", { className: "mt-8" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-baseline justify-between mb-3" }, /* @__PURE__ */ React.createElement("h2", { className: "text-[18px] font-semibold" }, "\u53EF\u884C\u65B9\u6848\u7D44\u5408 \xB7 ", combos.length, " \u500B"), /* @__PURE__ */ React.createElement("a", { href: "/planner/compare/", className: "btn btn-secondary btn-sm" }, "\u4E26\u6392\u6BD4\u8F03 \u2192")), /* @__PURE__ */ React.createElement("div", { className: "grid gap-3", style: { gridTemplateColumns: isNarrow ? "1fr" : "repeat(3, 1fr)" } }, combos.map((combo, i) => {
    const all = [...added, ...combo];
    const total = all.reduce((s, c) => s + (c.credits || 0), 0);
    const occupiedSlots = /* @__PURE__ */ new Set();
    all.forEach((c) => (c.slots || []).forEach((s) => (s.p || []).forEach((p) => occupiedSlots.add(`${s.d}:${p}`))));
    const empty = 75 - occupiedSlots.size;
    const comboKey = all.map((c) => c.code).sort().join(",");
    const state = saveStates[comboKey] || "";
    const saving = state === "saving";
    const saved = state.startsWith("saved:");
    const error = state.startsWith("error:") ? state.slice(6) : "";
    return /* @__PURE__ */ React.createElement("div", { key: i, className: "app-card p-3" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between mb-2" }, /* @__PURE__ */ React.createElement("span", { className: "text-xs font-semibold" }, "\u65B9\u6848 ", i + 1), /* @__PURE__ */ React.createElement("span", { className: "text-[11px]", style: { color: "var(--text-muted)" } }, total, " \u5B78\u5206 \xB7 ", empty, " \u7A7A\u5802")), /* @__PURE__ */ React.createElement(ScheduleGrid, { courses: all, mini: true }), /* @__PURE__ */ React.createElement("p", { className: "text-[11px] mt-2 truncate", style: { color: "var(--text-muted)" } }, "\uFF0B ", combo.map((c) => c.name).join(" \xB7 ") || "\u7121\u65B0\u589E"), /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-2 mt-2" }, /* @__PURE__ */ React.createElement(
      "button",
      {
        type: "button",
        className: `btn btn-sm flex-1 ${saved ? "btn-secondary" : "btn-primary"}`,
        disabled: saving || saved,
        onClick: () => saveCombo(comboKey, all, `\u65B9\u6848 ${i + 1}`)
      },
      saving ? "\u5132\u5B58\u4E2D\u2026" : saved ? "\u2713 \u5DF2\u5132\u5B58" : "\u5132\u5B58\u6B64\u65B9\u6848"
    ), saved && payload.my_schedules_url && /* @__PURE__ */ React.createElement(
      "a",
      {
        href: payload.my_schedules_url,
        className: "text-[11px]",
        style: { color: "var(--primary-700)", flexShrink: 0 }
      },
      "\u6211\u7684\u65B9\u6848 \u2192"
    )), error && /* @__PURE__ */ React.createElement("p", { className: "text-[11px] mt-1", style: { color: "var(--danger-600)" } }, error));
  })))));
}
function Metric({ label, value, hint, good, bad }) {
  return /* @__PURE__ */ React.createElement("div", { className: "flex items-baseline justify-between text-[13px]" }, /* @__PURE__ */ React.createElement("span", { style: { color: "var(--text-muted)" } }, label), /* @__PURE__ */ React.createElement("span", { style: {
    fontWeight: 600,
    color: good ? "var(--success-500)" : bad ? "var(--danger-500)" : "var(--text)",
    fontVariantNumeric: "tabular-nums"
  } }, value, hint && /* @__PURE__ */ React.createElement("span", { style: { color: "var(--text-soft)", fontWeight: 400, marginLeft: 4, fontSize: 11 } }, hint)));
}
function CompareApp() {
  const payload = useMemo(() => _readPayload("compare-payload") || {}, []);
  const lookup = useMemo(() => _buildLookup(payload.all_courses), [payload]);
  const isStacked = useIsNarrow(COMPARE_STACK_QUERY);
  const plans = payload.plans || [];
  return /* @__PURE__ */ React.createElement("div", { style: { minHeight: "100%", background: "var(--bg)" } }, /* @__PURE__ */ React.createElement("div", { style: { maxWidth: 1440, margin: "0 auto", padding: isStacked ? "16px" : "24px" } }, /* @__PURE__ */ React.createElement("div", { className: "flex items-baseline justify-between mb-1" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement(
    "a",
    {
      href: "/planner/",
      className: "text-xs inline-flex items-center gap-1 mb-1",
      style: { color: "var(--text-muted)" }
    },
    "\u2190 \u8FD4\u56DE\u8AB2\u8868\u7DE8\u8F2F"
  ), /* @__PURE__ */ React.createElement("h1", { className: "text-[24px] font-bold tracking-tight" }, "\u4E26\u6392\u6BD4\u8F03\u65B9\u6848"))), /* @__PURE__ */ React.createElement("p", { className: "text-sm mb-5", style: { color: "var(--text-muted)" } }, "\u4E26\u5217\u6AA2\u8996\u65B9\u6848\u5DEE\u7570\u3002\u65B0\u52A0\u8AB2\u7A0B\u7DA0\u6846\u3001\u79FB\u9664\u7D05\u6846\u3002"), !payload.available && /* @__PURE__ */ React.createElement("div", { className: "app-card p-5 text-[13.5px]", style: { color: "var(--text-muted)" } }, "\u5C1A\u672A\u767B\u5165\u6216\u6C92\u6709\u53EF\u6BD4\u8F03\u7684\u65B9\u6848 \u2014 \u5148\u5230 ", /* @__PURE__ */ React.createElement(
    "a",
    {
      className: "underline",
      href: "/login/",
      style: { color: "var(--primary-700)" }
    },
    "\u767B\u5165\u9801"
  ), "\uFF0C\u6216\u56DE\u5230", /* @__PURE__ */ React.createElement("a", { className: "underline", href: "/planner/", style: { color: "var(--primary-700)" } }, "\u8AB2\u8868\u7DE8\u8F2F"), "\uFF0C\u5728\u53EF\u884C\u65B9\u6848\u7D44\u5408\u5361\u7247\u4E0A\u6309\u300C\u5132\u5B58\u6B64\u65B9\u6848\u300D\u3002"), payload.available && plans.length === 0 && /* @__PURE__ */ React.createElement("div", { className: "app-card p-5 text-[13.5px]", style: { color: "var(--text-muted)" } }, /* @__PURE__ */ React.createElement("p", null, "\u5C1A\u672A\u5132\u5B58\u4EFB\u4F55\u65B9\u6848\u3002\u56DE\u5230\u8AB2\u8868\u7DE8\u8F2F\uFF0C\u5728\u53EF\u884C\u65B9\u6848\u7D44\u5408\u5361\u7247\u4E0A\u6309\u300C\u5132\u5B58\u6B64\u65B9\u6848\u300D\uFF0C\u5132\u5B58\u5F8C\u5C31\u80FD\u5728\u9019\u88E1\u4E26\u6392\u6BD4\u8F03\u3002"), /* @__PURE__ */ React.createElement(
  "a",
  {
    href: "/planner/",
    className: "btn btn-primary btn-sm mt-3",
    style: { minHeight: 44, display: "inline-flex", alignItems: "center" }
  },
  "\u524D\u5F80\u8AB2\u8868\u7DE8\u8F2F"
)), payload.available && plans.length > 0 && /* @__PURE__ */ React.createElement("div", { style: { display: "grid", gap: 16, gridTemplateColumns: isStacked ? "1fr" : `repeat(${Math.max(plans.length, 1)}, 1fr)` } }, plans.map((p) => {
    const courses = (p.course_codes || []).map((code) => lookup[code]).filter(Boolean);
    const addedCodes = p.summary?.added || [];
    const removedCodes = p.summary?.removed || [];
    const accent = p.is_base ? "var(--primary-700)" : (p.summary?.conflicts || 0) > 0 ? "var(--danger-500)" : "var(--accent-500)";
    return /* @__PURE__ */ React.createElement("section", { key: p.id, style: { minWidth: 0 } }, /* @__PURE__ */ React.createElement("header", { style: {
      position: "sticky",
      top: 0,
      zIndex: 10,
      background: "var(--bg)",
      paddingBottom: 8,
      marginBottom: 8,
      borderBottom: `2px solid ${accent}`
    } }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-2", style: { flexWrap: "wrap" } }, /* @__PURE__ */ React.createElement("span", { style: { width: 8, height: 8, borderRadius: "50%", background: accent } }), /* @__PURE__ */ React.createElement("p", { className: "font-semibold text-[15px]", style: { minWidth: 0, wordBreak: "keep-all", overflowWrap: "anywhere" } }, p.name), p.is_base && /* @__PURE__ */ React.createElement(
      "span",
      {
        className: "badge",
        style: { background: "var(--primary-100)", color: "var(--primary-700)", whiteSpace: "nowrap", flexShrink: 0 }
      },
      "\u57FA\u6E96"
    ), p.summary?.delay_risk && /* @__PURE__ */ React.createElement(
      "span",
      {
        className: "badge",
        style: { background: "var(--danger-100)", color: "var(--danger-600)", whiteSpace: "nowrap", flexShrink: 0 }
      },
      "\u53EF\u80FD\u5EF6\u7562"
    )), /* @__PURE__ */ React.createElement("p", { className: "text-xs mt-0.5", style: { color: "var(--text-muted)" } }, p.summary?.credits ?? 0, " \u5B78\u5206 \xB7 ", p.summary?.empty ?? 0, " \u7A7A\u5802\u7BC0", (p.summary?.conflicts || 0) > 0 && ` \xB7 ${p.summary.conflicts} \u8655\u885D\u5802`)))), isStacked ? /* @__PURE__ */ React.createElement("div", { className: "table-scroll" }, /* @__PURE__ */ React.createElement(ScheduleGrid, { courses, compact: true, narrowLegible: true, addedIds: addedCodes, removedIds: removedCodes })) : /* @__PURE__ */ React.createElement(ScheduleGrid, { courses, compact: true, addedIds: addedCodes, removedIds: removedCodes }), /* @__PURE__ */ React.createElement("div", { className: "app-card p-3 mt-3 space-y-2.5" }, /* @__PURE__ */ React.createElement(Metric, { label: "\u7E3D\u5B78\u5206", value: p.summary?.credits ?? 0, hint: "\u2265 16 / \u2264 25" }), /* @__PURE__ */ React.createElement(Metric, { label: "\u7A7A\u5802\u7BC0\u6578", value: p.summary?.empty ?? 0 }), /* @__PURE__ */ React.createElement(
      Metric,
      {
        label: "\u885D\u5802",
        value: (p.summary?.conflicts ?? 0) === 0 ? "\u7121" : p.summary.conflicts,
        good: (p.summary?.conflicts ?? 0) === 0
      }
    )), /* @__PURE__ */ React.createElement("div", { className: "app-card p-3 mt-3" }, /* @__PURE__ */ React.createElement("p", { className: "text-xs font-semibold mb-2", style: { color: "var(--text-muted)" } }, "\u5404\u8EAB\u5206\u5225\u7562\u696D\u7F3A\u984D\u5F71\u97FF"), !p.summary?.grad_available ? /* @__PURE__ */ React.createElement("p", { className: "text-[12.5px]", style: { color: "var(--text-muted)" } }, "\u5C1A\u672A\u8A2D\u5B9A\u8EAB\u5206\u5225\uFF0C\u7121\u6CD5\u8A08\u7B97\u7562\u696D\u7F3A\u984D \u2014 \u53EF\u81F3", /* @__PURE__ */ React.createElement(
      "a",
      {
        className: "underline",
        href: "/graduation/",
        style: { color: "var(--primary-700)" }
      },
      "\u7562\u696D\u898F\u5283\u9801"
    ), "\u8A2D\u5B9A\u3002") : /* @__PURE__ */ React.createElement("ul", { className: "space-y-1.5 text-[13px]" }, Object.entries(p.summary.deficits || {}).map(([name, deficit]) => {
      const delta = (p.summary.deficit_delta || {})[name] || 0;
      return /* @__PURE__ */ React.createElement("li", { key: name, className: "flex items-baseline justify-between gap-2" }, /* @__PURE__ */ React.createElement("span", { className: "min-w-0 truncate" }, name), /* @__PURE__ */ React.createElement("span", { style: { fontVariantNumeric: "tabular-nums", flexShrink: 0 } }, deficit === 0 ? "\u5DF2\u9054\u6A19" : `\u5C1A\u7F3A ${deficit} \u5B78\u5206`, delta !== 0 && /* @__PURE__ */ React.createElement("span", { style: {
        marginLeft: 4,
        fontSize: 11,
        color: delta < 0 ? "var(--success-500)" : "var(--danger-500)"
      } }, "\uFF08\u8F03\u57FA\u6E96 ", delta < 0 ? delta : `+${delta}`, "\uFF09")));
    }), Object.keys(p.summary.deficits || {}).length === 0 && /* @__PURE__ */ React.createElement("li", { style: { color: "var(--text-muted)" } }, "\uFF08\u7121\u8EAB\u5206\u5225\u8CC7\u6599\uFF09"))), /* @__PURE__ */ React.createElement("div", { className: "app-card p-3 mt-3" }, /* @__PURE__ */ React.createElement("p", { className: "text-xs font-semibold mb-2", style: { color: "var(--text-muted)" } }, "\u8207\u57FA\u6E96\u5DEE\u7570"), /* @__PURE__ */ React.createElement("ul", { className: "space-y-1.5 text-[13px]" }, addedCodes.map((code) => {
      const c = lookup[code];
      return /* @__PURE__ */ React.createElement("li", { key: code, className: "flex items-center gap-2" }, /* @__PURE__ */ React.createElement("span", { style: { color: "var(--success-500)" } }, "\uFF0B"), /* @__PURE__ */ React.createElement("span", null, c ? c.name : code));
    }), removedCodes.map((code) => {
      const c = lookup[code];
      return /* @__PURE__ */ React.createElement("li", { key: code, className: "flex items-center gap-2" }, /* @__PURE__ */ React.createElement("span", { style: { color: "var(--danger-500)" } }, "\uFF0D"), /* @__PURE__ */ React.createElement("span", { style: { textDecoration: "line-through", color: "var(--text-muted)" } }, c ? c.name : code));
    }), addedCodes.length === 0 && removedCodes.length === 0 && /* @__PURE__ */ React.createElement("li", { style: { color: "var(--text-muted)" } }, "\uFF08\u7121\u5DEE\u7570\uFF09"))));
  }))));
}
window.PlannerApp = PlannerApp;
window.CompareApp = CompareApp;
