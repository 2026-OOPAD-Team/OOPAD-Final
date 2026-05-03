// Planner React components (P3 Planner + P4 Compare)
// Loaded via <script type="text/babel">. Uses MOCK from mock-data.js.
const { useState, useMemo, useEffect, useRef } = React;

const DAY_LABELS = ['一','二','三','四','五'];
const PERIOD_LABELS = ['1','2','3','4','5','6','7','8','9','10','A','B','C','D','E'];

// Course color tokens are driven by CSS — see styles/tokens.css [.course-c0…c6].
// This component just stamps data-color="N"; CSS provides bg/fg/border per theme.
function colorIdx(idx) { return idx % 7; }

// ─── Schedule Grid (in-app, more sophisticated than tsg) ───
function ScheduleGrid({ courses, candidates = [], compact = false, mini = false, removedIds = [], addedIds = [], onCourseClick, onRemove }) {
  // courses: array of full course objects placed
  // build a map: 'd:p' -> course
  const map = useMemo(() => {
    const m = {};
    courses.forEach((c, i) => {
      c.slots.forEach(s => s.p.forEach(p => {
        m[`${s.d}:${p}`] = { c, ci: colorIdx(i), idx: i };
      }));
    });
    return m;
  }, [courses]);

  const cellH = mini ? 16 : compact ? 28 : 38;
  const fontSize = mini ? 7 : compact ? 10.5 : 12;
  const showTimes = !mini && !compact;

  return (
    <div className="overflow-hidden" style={{
      display: 'grid', gridTemplateColumns: `${mini? 18 : compact ? 28 : 36}px repeat(5, 1fr)`,
      gridAutoRows: cellH + 'px',
      border: '1px solid var(--border)', borderRadius: 'var(--radius)',
      background: 'var(--bg-elevated)', userSelect: 'none',
    }}>
      <div className="tsg-cell tsg-cell-header"></div>
      {DAY_LABELS.map((d,i) =>
        <div key={i} className="tsg-cell tsg-cell-header" style={{fontSize: mini?8:11.5}}>
          {mini ? d : '週'+d}
        </div>
      )}
      {PERIOD_LABELS.map((p, pi) => (
        <React.Fragment key={p}>
          <div className="tsg-cell tsg-cell-rowhead" style={{fontSize: mini?8:11}}>{p}</div>
          {DAY_LABELS.map((_, di) => {
            const cell = map[`${di}:${p}`];
            const isRemoved = cell && removedIds.includes(cell.c.id);
            const isAdded = cell && addedIds.includes(cell.c.id);
            if (!cell) return <div key={di} className="tsg-cell" data-state="empty"/>;
            const overrideBorder = isRemoved ? 'var(--danger-400)' : isAdded ? 'var(--success-500)' : null;
            return (
              <div key={di} className={`tsg-cell course-c${cell.ci}`} data-state="filled"
                onClick={() => onCourseClick?.(cell.c)}
                onContextMenu={(e) => { e.preventDefault(); onRemove?.(cell.c); }}
                style={{
                  margin: '-0.5px',
                  cursor: onCourseClick ? 'pointer' : 'default',
                  position: 'relative',
                  ...(overrideBorder ? { border: `1px solid ${overrideBorder}` } : {}),
                  outline: isAdded ? '1.5px solid var(--success-500)' : isRemoved ? '1.5px solid var(--danger-400)' : 'none',
                  outlineOffset: '-1.5px',
                }}>
                <div style={{
                  position:'absolute', inset: 0, padding: mini? 1 : 3,
                  display:'flex', flexDirection:'column', justifyContent:'center', alignItems:'center',
                  fontSize: fontSize, fontWeight: 600,
                  textAlign:'center', lineHeight: 1.1,
                  textDecoration: isRemoved ? 'line-through' : 'none',
                  opacity: isRemoved ? 0.6 : 1,
                }}>
                  {cell.c.name}
                  {!mini && !compact && <span style={{fontWeight:400, opacity:.7, fontSize: 9.5}}>{cell.c.id}</span>}
                </div>
              </div>
            );
          })}
        </React.Fragment>
      ))}
    </div>
  );
}

// ─── Course chip in candidate pool ───
function CandidateChip({ course, status, onToggle, onRemove }) {
  const conflict = status === 'conflict';
  const selected = status === 'selected';
  return (
    <div className="hot" data-hot={`cand-${course.id}`} onClick={() => onToggle?.(course)}
      style={{
        background: selected ? 'var(--primary-700)' : conflict ? 'var(--danger-50)' : 'var(--bg-elevated)',
        color: selected ? '#fff' : conflict ? 'var(--danger-700)' : 'var(--text)',
        border: `1px solid ${selected ? 'var(--primary-700)' : conflict ? 'var(--danger-400)' : 'var(--border)'}`,
        borderRadius: 'var(--radius)', padding: '8px 10px',
        cursor: 'pointer', fontSize: 13, display:'flex', alignItems:'center', gap: 8,
        transition: 'all .12s',
      }}>
      <div className="flex-1 min-w-0">
        <p style={{fontWeight:600, fontSize: 13}}>{course.name}</p>
        <p style={{fontSize:11, opacity:.75, fontFamily:'var(--font-mono)'}}>{course.teacher} · {course.credits}學分</p>
      </div>
      {conflict && <span className="badge badge-conflict" style={{flexShrink:0}}>衝堂</span>}
      {selected && <span style={{fontSize:11, opacity:.85}}>✓</span>}
    </div>
  );
}

// ═══════════════════════ PLANNER (P3) ═══════════════════════
function PlannerApp() {
  // 4 already-added courses
  const [addedIds, setAddedIds] = useState(['CSIE2110','CSIE2120','MATH1010','GETW1102']);
  // candidate pool: 3 time slots, 2-3 candidates each
  const [poolGroups, setPoolGroups] = useState([
    { id:'g1', label:'週二 6–8 節', candidates:['CSIE3170','GEAI1001'], picked:'CSIE3170' },
    { id:'g2', label:'週四 5–7 節', candidates:['MATH1010','CSIE3110'], picked:null },
    { id:'g3', label:'週四 8–10 節', candidates:['CSIE4520','CSIE3220'], picked:null },
  ]);
  const [showCombos, setShowCombos] = useState(true);

  const added = addedIds.map(MOCK_HELPERS.byId);

  function toggleCandidate(groupId, courseId) {
    setPoolGroups(gs => gs.map(g => g.id === groupId ? { ...g, picked: g.picked === courseId ? null : courseId } : g));
  }

  function removeFromAdded(c) {
    setAddedIds(ids => ids.filter(x => x !== c.id));
  }

  function addCandidateToPool() {
    // demo no-op (would open modal)
    alert('已加入候選池（demo 略）');
  }

  // generate combos: cartesian of picked groups
  const combos = useMemo(() => {
    const variations = poolGroups.map(g => g.candidates.map(MOCK_HELPERS.byId));
    // Build Cartesian product up to 6
    let combos = [[]];
    variations.forEach(opts => {
      combos = combos.flatMap(prev => opts.map(o => [...prev, o]));
    });
    // Filter out internally-conflicting combos
    const baseCourses = added;
    const valid = combos.filter(combo => {
      const all = [...baseCourses, ...combo];
      for (let i=0;i<all.length;i++) for (let j=i+1;j<all.length;j++) {
        if (MOCK_HELPERS.isConflict(all[i], all[j])) return false;
      }
      return true;
    });
    return valid.slice(0, 6);
  }, [poolGroups, addedIds]);

  return (
    <div data-screen-label="P3 Planner · 課表編輯主頁" style={{minHeight:'100%', background:'var(--bg)'}}>
      <div id="nav-bar" className="hot" data-hot="top-nav"></div>
      <div style={{maxWidth:1280, margin:'0 auto', padding:'24px'}}>
        <div className="flex items-baseline justify-between mb-1">
          <h1 className="text-[24px] font-bold tracking-tight">課表編輯</h1>
          <span className="text-xs" style={{color:'var(--text-muted)', fontFamily:'var(--font-mono)'}}>P3 · UC-3</span>
        </div>
        <p className="text-sm mb-5" style={{color:'var(--text-muted)'}}>左側是已加入的課程，右側是候選池。每個時段挑一門候選，自動排列組合不衝堂方案。</p>

        <div style={{display:'grid', gap:20, gridTemplateColumns:'1.2fr 1fr'}}>
          {/* LEFT */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-semibold">我的課表</p>
                <p className="text-xs" style={{color:'var(--text-muted)'}}>已加入 {added.length} 門 · {added.reduce((s,c)=>s+c.credits,0)} 學分</p>
              </div>
              <div className="flex gap-2">
                <button className="btn btn-ghost btn-sm">復原 ↶</button>
                <button className="btn btn-ghost btn-sm">重做 ↷</button>
              </div>
            </div>
            <div className="hot" data-hot="planner-grid">
              <ScheduleGrid courses={added} onRemove={removeFromAdded} compact={false}/>
            </div>
            <p className="text-[11px]" style={{color:'var(--text-soft)'}}>右鍵點選課程方塊可移除</p>
          </div>

          {/* RIGHT — candidate pool */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <p className="text-sm font-semibold">候選池</p>
              <button className="btn btn-secondary btn-sm hot" data-hot="add-candidate" onClick={addCandidateToPool}>＋ 新增候選</button>
            </div>
            <div className="space-y-3">
              {poolGroups.map(g => (
                <div key={g.id} className="app-card p-3 hot" data-hot={`pool-${g.id}`}>
                  <div className="flex items-center justify-between mb-2">
                    <p className="text-xs font-semibold" style={{color:'var(--text-muted)'}}>{g.label}</p>
                    <span className="text-[11px]" style={{color:'var(--text-soft)'}}>選 1 / {g.candidates.length}</span>
                  </div>
                  <div className="space-y-2">
                    {g.candidates.map(cid => {
                      const c = MOCK_HELPERS.byId(cid);
                      const conflict = added.some(a => MOCK_HELPERS.isConflict(a, c));
                      const status = g.picked === cid ? 'selected' : conflict ? 'conflict' : 'default';
                      return <CandidateChip key={cid} course={c} status={status}
                        onToggle={() => !conflict && toggleCandidate(g.id, cid)}/>;
                    })}
                  </div>
                </div>
              ))}
            </div>

            <button className="btn btn-primary w-full hot" data-hot="generate-combos" onClick={() => setShowCombos(true)}>
              產生方案組合 ({combos.length})
            </button>
          </div>
        </div>

        {/* Combos */}
        {showCombos && (
          <div className="mt-8">
            <div className="flex items-baseline justify-between mb-3">
              <h2 className="text-[18px] font-semibold">可行方案組合 · {combos.length} 個</h2>
              <a href="planner-compare.html" className="btn btn-secondary btn-sm hot" data-hot="open-compare">並排比較 →</a>
            </div>
            <div className="grid gap-3" style={{gridTemplateColumns:'repeat(3, 1fr)'}}>
              {combos.map((combo, i) => {
                const total = [...added, ...combo].reduce((s,c)=>s+c.credits,0);
                const empty = 75 - [...added, ...combo].reduce((s,c)=>s+c.slots.reduce((ss,sl)=>ss+sl.p.length,0), 0);
                return (
                  <div key={i} className="app-card p-3 hot" data-hot={`combo-${i}`} style={{cursor:'pointer'}}>
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-xs font-semibold">方案 {i+1}</span>
                      <span className="text-[11px]" style={{color:'var(--text-muted)'}}>{total} 學分 · {empty} 空堂</span>
                    </div>
                    <ScheduleGrid courses={[...added, ...combo]} mini/>
                    <p className="text-[11px] mt-2 truncate" style={{color:'var(--text-muted)'}}>
                      ＋ {combo.map(c=>c.name).join(' · ') || '無新增'}
                    </p>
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

// ═══════════════════════ COMPARE (P4) ═══════════════════════
function CompareApp() {
  const baseAdded = ['CSIE2110','CSIE2120','MATH1010','GETW1102'];

  // 3 named plans
  const plans = [
    { id:'aggressive', name:'衝刺 23 學分', tone:'accent',
      added: [...baseAdded, 'CSIE3170','CSIE3110','CSIE4130','CSIE3220'],
      removed: [],
      summary:{ credits:23, empty:8, conflicts:0, gradImpact:'-3 門必修', estGrad:'大四下' } },
    { id:'balanced', name:'均衡 19 學分', tone:'primary', isBase:true,
      added: [...baseAdded, 'CSIE3170','CSIE3110','GEAI1001'],
      removed: [],
      summary:{ credits:19, empty:14, conflicts:0, gradImpact:'-2 門必修', estGrad:'大四下' } },
    { id:'safe', name:'保守 17 學分', tone:'neutral',
      added: [...baseAdded, 'CSIE3170','GEAI1001'],
      removed: ['MATH1010'],
      summary:{ credits:17, empty:18, conflicts:0, gradImpact:'-1 門必修 / 雙主修延期', estGrad:'+1 學期' } },
  ];

  return (
    <div data-screen-label="P4 Compare · 並排比較方案" style={{minHeight:'100%', background:'var(--bg)'}}>
      <div id="nav-bar" className="hot" data-hot="top-nav"></div>
      <div style={{maxWidth:1440, margin:'0 auto', padding:'24px'}}>
        <div className="flex items-baseline justify-between mb-1">
          <div>
            <a href="planner.html" className="text-xs inline-flex items-center gap-1 mb-1" style={{color:'var(--text-muted)'}}>← 返回課表編輯</a>
            <h1 className="text-[24px] font-bold tracking-tight">並排比較方案</h1>
          </div>
          <span className="text-xs" style={{color:'var(--text-muted)', fontFamily:'var(--font-mono)'}}>P4 · UC-4 · 最大賣點</span>
        </div>
        <p className="text-sm mb-5" style={{color:'var(--text-muted)'}}>從你儲存的方案中挑 2–3 個，並列檢視差異。新加課程綠框、移除紅框。</p>

        {/* select bar */}
        <div className="app-card p-3 mb-4 flex items-center gap-3 flex-wrap hot" data-hot="select-bar">
          <span className="text-sm font-semibold">比較：</span>
          {plans.map(p => (
            <span key={p.id} className="chip" data-selected="true">{p.name}</span>
          ))}
          <span className="chip" style={{borderStyle:'dashed', color:'var(--text-soft)'}}>＋ 加入第 4 個方案</span>
          <div className="flex-1"/>
          <button className="btn btn-ghost btn-sm">同步滾動 ✓</button>
          <button className="btn btn-secondary btn-sm">儲存比較</button>
        </div>

        {/* 3-column compare */}
        <div style={{display:'grid', gap:16, gridTemplateColumns:'repeat(3, 1fr)'}}>
          {plans.map(p => {
            const courses = p.added.map(MOCK_HELPERS.byId).filter(Boolean);
            const newIds = p.added.filter(id => !baseAdded.includes(id));
            const accent = p.tone === 'accent' ? 'var(--accent-500)' : p.tone === 'primary' ? 'var(--primary-700)' : 'var(--gray-500)';
            return (
              <section key={p.id} className="hot" data-hot={`plan-${p.id}`}>
                {/* sticky header */}
                <header style={{
                  position:'sticky', top:0, zIndex:10,
                  background:'var(--bg)', paddingBottom:8, marginBottom:8,
                  borderBottom:`2px solid ${accent}`,
                }}>
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="dot" style={{color: accent, width:8, height:8}}/>
                        <p className="font-semibold text-[15px]">{p.name}</p>
                        {p.isBase && <span className="badge" style={{background:'var(--primary-100)', color:'var(--primary-700)'}}>基準</span>}
                      </div>
                      <p className="text-xs mt-0.5" style={{color:'var(--text-muted)'}}>{p.summary.credits} 學分 · {p.summary.empty} 空堂節 · 預估 {p.summary.estGrad} 畢業</p>
                    </div>
                  </div>
                </header>

                {/* schedule */}
                <ScheduleGrid courses={courses} compact addedIds={newIds} removedIds={p.removed}/>

                {/* metrics */}
                <div className="app-card p-3 mt-3 space-y-2.5">
                  <Metric label="總學分" value={p.summary.credits} hint="≥ 16 / ≤ 25"/>
                  <Metric label="空堂節數" value={p.summary.empty}/>
                  <Metric label="衝堂" value={p.summary.conflicts === 0 ? '無' : p.summary.conflicts} good={p.summary.conflicts === 0}/>
                  <Metric label="畢業缺額影響" value={p.summary.gradImpact}/>
                  <Metric label="預估畢業" value={p.summary.estGrad} bad={p.summary.estGrad.includes('+')}/>
                </div>

                {/* diff list */}
                <div className="app-card p-3 mt-3">
                  <p className="text-xs font-semibold mb-2" style={{color:'var(--text-muted)'}}>與基準差異</p>
                  <ul className="space-y-1.5 text-[13px]">
                    {newIds.length > 0 && newIds.map(id => {
                      const c = MOCK_HELPERS.byId(id);
                      return <li key={id} className="flex items-center gap-2"><span style={{color:'var(--success-500)'}}>＋</span><span>{c.name}</span></li>;
                    })}
                    {p.removed.map(id => {
                      const c = MOCK_HELPERS.byId(id);
                      return <li key={id} className="flex items-center gap-2"><span style={{color:'var(--danger-500)'}}>－</span><span style={{textDecoration:'line-through', color:'var(--text-muted)'}}>{c.name}</span></li>;
                    })}
                    {newIds.length === 0 && p.removed.length === 0 && (
                      <li style={{color:'var(--text-muted)'}}>（無差異）</li>
                    )}
                  </ul>
                </div>

                <button className="btn btn-secondary w-full mt-3 btn-sm">設為當前課表</button>
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function Metric({ label, value, hint, good, bad }) {
  return (
    <div className="flex items-baseline justify-between text-[13px]">
      <span style={{color:'var(--text-muted)'}}>{label}</span>
      <span style={{
        fontWeight: 600,
        color: good ? 'var(--success-500)' : bad ? 'var(--danger-500)' : 'var(--text)',
        fontVariantNumeric: 'tabular-nums',
      }}>
        {value}{hint && <span style={{color:'var(--text-soft)', fontWeight: 400, marginLeft: 4, fontSize: 11}}>{hint}</span>}
      </span>
    </div>
  );
}

window.PlannerApp = PlannerApp;
window.CompareApp = CompareApp;
