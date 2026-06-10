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

const { useState, useMemo } = React;

const DAY_LABELS = ['一', '二', '三', '四', '五'];
const PERIOD_LABELS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'A', 'B', 'C', 'D', 'E'];

// Course color tokens are driven by CSS — see styles/tokens.css [.course-c0…c6].
function colorIdx(idx) { return idx % 7; }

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

// ─── Schedule Grid (renders ``slots: [{d, p:[...]}]`` shape) ────────
function ScheduleGrid({
  courses,
  compact = false,
  mini = false,
  removedIds = [],
  addedIds = [],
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

  const cellH = mini ? 16 : compact ? 28 : 38;
  const fontSize = mini ? 7 : compact ? 10.5 : 12;

  return (
    <div className="overflow-hidden" style={{
      display: 'grid',
      gridTemplateColumns: `${mini ? 18 : compact ? 28 : 36}px repeat(5, 1fr)`,
      gridAutoRows: cellH + 'px',
      border: '1px solid var(--border)', borderRadius: 'var(--radius)',
      background: 'var(--bg-elevated)', userSelect: 'none',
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
            const cell = map[`${di}:${pi + 1}`];
            const isRemoved = cell && removedIds.includes(cell.c.code);
            const isAdded = cell && addedIds.includes(cell.c.code);
            if (!cell) return <div key={di} className="tsg-cell" data-state="empty" />;
            const overrideBorder = isRemoved
              ? 'var(--danger-400)'
              : isAdded ? 'var(--success-500)' : null;
            const interactive = Boolean(onCourseClick || onRemove);
            return (
              <div key={di} className={`tsg-cell course-c${cell.ci}`} data-state="filled"
                onClick={() => onCourseClick?.(cell.c)}
                onContextMenu={(e) => { e.preventDefault(); onRemove?.(cell.c); }}
                title={cell.c.annotation || undefined}
                {...(interactive ? {
                  role: 'button',
                  tabIndex: 0,
                  'aria-label': cell.c.name,
                  onKeyDown: (e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onCourseClick?.(cell.c);
                    } else if (e.key === 'Delete' || e.key === 'Backspace') {
                      e.preventDefault();
                      onRemove?.(cell.c);
                    }
                  },
                } : {})}
                style={{
                  margin: '-0.5px',
                  cursor: onCourseClick ? 'pointer' : 'default',
                  position: 'relative',
                  ...(overrideBorder ? { border: `1px solid ${overrideBorder}` } : {}),
                  outline: isAdded ? '1.5px solid var(--success-500)'
                    : isRemoved ? '1.5px solid var(--danger-400)' : 'none',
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
                  {cell.c.name}
                  {!mini && !compact &&
                    <span style={{ fontWeight: 400, opacity: 0.7, fontSize: 9.5 }}>{cell.c.code}</span>}
                </div>
              </div>
            );
          })}
        </React.Fragment>
      ))}
    </div>
  );
}

// ─── Candidate chip in the pool ───────────────────────────────────────
function CandidateChip({ course, status, onToggle, onEnroll, enrollState }) {
  const conflict = status === 'conflict';
  const selected = status === 'selected';
  const enrolling = enrollState === 'saving';
  const enrollError = enrollState && enrollState.startsWith('error:')
    ? enrollState.slice(6) : '';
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
      </div>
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
    </div>
  );
}

// ═══════════════════════ PLANNER (UC-3) ═══════════════════════
function PlannerApp() {
  const payload = useMemo(() => _readPayload('planner-payload') || {}, []);
  const lookup = useMemo(() => _buildLookup(payload.all_courses), [payload]);

  const [addedCodes, setAddedCodes] = useState(payload.enrolled_codes || []);
  const [poolGroups, setPoolGroups] = useState(payload.candidate_buckets || []);
  // UC-3 step 4 — combo save state, keyed by the combo's code list.
  // Values: 'saving' | 'saved:<version_id>' | 'error:<message>'.
  const [saveStates, setSaveStates] = useState({});
  // 直接選課 per-chip state: 'saving' | 'error:<message>'. A successful
  // enroll adds the code to addedCodes, which removes the chip from the
  // pool (the course now lives on the left grid).
  const [enrollStates, setEnrollStates] = useState({});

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

  function removeFromAdded(c) {
    setAddedCodes((codes) => codes.filter((x) => x !== c.code));
  }

  // Generate combinations: Cartesian product of one pick per bucket.
  const combos = useMemo(() => {
    if (poolGroups.length === 0) return [];
    const variations = poolGroups.map((g) =>
      (g.candidates || []).map((code) => lookup[code]).filter(Boolean),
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
      <div style={{ maxWidth: 1280, margin: '0 auto', padding: '24px' }}>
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
          <div style={{ display: 'grid', gap: 20, gridTemplateColumns: '1.2fr 1fr' }}>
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
              <ScheduleGrid courses={added} onRemove={removeFromAdded} />
              <p className="text-[11px]" style={{ color: 'var(--text-soft)' }}>右鍵（或選取後按 Delete）可移除課程方塊</p>
            </div>

            {/* RIGHT — candidate pool */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-sm font-semibold">候選池</p>
              </div>
              {poolGroups.length === 0 ? (
                <div className="app-card p-4 text-[12.5px]" style={{ color: 'var(--text-muted)' }}>
                  候選池是空的 — 用上方排課工具的
                  「<a className="underline" href="/planner/batch-add/" style={{ color: 'var(--primary-700)' }}>批次加入</a>」挑課加入，
                  或到「<a className="underline" href="/planner/empty-slots/" style={{ color: 'var(--primary-700)' }}>空堂推薦</a>」看哪些課塞得進你的空堂。
                </div>
              ) : (
                <div className="space-y-3">
                  {poolGroups.map((g) => (
                    <div key={g.id} className="app-card p-3">
                      <div className="flex items-center justify-between mb-2">
                        <p className="text-xs font-semibold" style={{ color: 'var(--text-muted)' }}>{g.label}</p>
                        <span className="text-[11px]" style={{ color: 'var(--text-soft)' }}>
                          選 1 / {(g.candidates || []).length}
                        </span>
                      </div>
                      <div className="space-y-2">
                        {(g.candidates || []).map((cid) => {
                          const c = lookup[cid];
                          // A candidate already on the schedule (e.g.
                          // just direct-enrolled) is no longer a
                          // candidate — it lives on the left grid now.
                          if (!c || addedCodes.includes(cid)) return null;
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
                            />
                          );
                        })}
                      </div>
                    </div>
                  ))}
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
            <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(3, 1fr)' }}>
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
  const plans = payload.plans || [];

  return (
    <div style={{ minHeight: '100%', background: 'var(--bg)' }}>
      <div style={{ maxWidth: 1440, margin: '0 auto', padding: '24px' }}>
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

        {payload.available && (
          <div style={{ display: 'grid', gap: 16, gridTemplateColumns: `repeat(${Math.max(plans.length, 1)}, 1fr)` }}>
            {plans.map((p) => {
              const courses = (p.course_codes || []).map((code) => lookup[code]).filter(Boolean);
              const addedCodes = p.summary?.added || [];
              const removedCodes = p.summary?.removed || [];
              const accent = p.is_base
                ? 'var(--primary-700)'
                : (p.summary?.conflicts || 0) > 0
                  ? 'var(--danger-500)' : 'var(--accent-500)';
              return (
                <section key={p.id}>
                  <header style={{
                    position: 'sticky', top: 0, zIndex: 10,
                    background: 'var(--bg)', paddingBottom: 8, marginBottom: 8,
                    borderBottom: `2px solid ${accent}`,
                  }}>
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="flex items-center gap-2">
                          <span style={{ width: 8, height: 8, borderRadius: '50%', background: accent }} />
                          <p className="font-semibold text-[15px]">{p.name}</p>
                          {p.is_base && (
                            <span className="badge"
                              style={{ background: 'var(--primary-100)', color: 'var(--primary-700)' }}>基準</span>
                          )}
                          {p.summary?.delay_risk && (
                            <span className="badge"
                              style={{ background: 'var(--danger-100)', color: 'var(--danger-600)' }}>可能延畢</span>
                          )}
                        </div>
                        <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                          {p.summary?.credits ?? 0} 學分 · {p.summary?.empty ?? 0} 空堂節
                          {(p.summary?.conflicts || 0) > 0 && ` · ${p.summary.conflicts} 處衝堂`}
                        </p>
                      </div>
                    </div>
                  </header>

                  <ScheduleGrid courses={courses} compact addedIds={addedCodes} removedIds={removedCodes} />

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
