const payloadText = document.getElementById('planner-payload') ? document.getElementById('planner-payload').textContent : '{}';
let payload = {};
try {
  payload = JSON.parse(payloadText);
} catch (e) {
  console.error("Invalid JSON payload", e);
  payload = { semesters: [], predictions: [], current_plan: {} };
}

const categoryMap = { "必修": 0, "通識": 1, "必選": 2, "選修": 3 };
const semestersData = payload.semesters || ['大一上', '大一下', '大二上', '大二下', '大三上', '大三下', '大四上', '大四下'];
const currentPlan = payload.current_plan || {};

const terms = semestersData.map((name, i) => {
  const planForTerm = currentPlan[String(i)] || [];
  const credits = planForTerm.reduce((acc, c) => acc + (c.credits || 0), 0);
  
  let status = 'planned';
  if (i < 3) status = 'done';
  else if (i === 3) status = 'current';

  return {
    name: name,
    credits: credits,
    status: status,
    cs: planForTerm.map(c => ({
      n: c.name,
      m: c.code,
      c: categoryMap[c.category] !== undefined ? categoryMap[c.category] : 0,
      anchor: c.code,
      locked: false
    }))
  };
});

const html = terms.map(t => {
  const statusBadge = t.status==='done' ? '<span class="badge" style="background:var(--success-500); color:#fff">已修</span>'
    : t.status==='current' ? '<span class="badge" style="background:var(--primary-700); color:#fff">本學期</span>'
    : '';
  return `<div class="term-col">
    <div class="term-head">
      <div class="flex items-baseline justify-between">
        <p class="text-[13px] font-semibold">${t.name}</p>
        ${statusBadge}
      </div>
      <p class="text-[10.5px] mt-0.5" style="color: var(--text-muted); font-family: var(--font-mono);">${t.cs.length} 門 · ${t.credits} 學分</p>
    </div>
    <div class="term-body ${t.status==='done'?'term-done':''} ${t.status==='current'?'term-current':''}" ondragover="dragOver(event)" ondrop="drop(event)">
      ${t.cs.map(c => `<div class="course-chip course-c${c.c} group" draggable="true" ondragstart="dragStart(event)" data-anchor="${c.anchor||''}" data-locked="${!!c.locked}">
        <button class="absolute -top-1.5 -right-1.5 w-4 h-4 rounded-full bg-red-500 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity z-10 hover:bg-red-600 shadow-sm" style="font-size: 10px;" onclick="removeCourse(event, this)">✕</button>
        <span class="font-medium hover:underline cursor-pointer" onclick="goToReview('${c.m}')">${c.n}</span>
        <span class="meta">${c.m}${c.locked?' · 🔒':''}</span>
      </div>`).join('')}
      <div style="border: 1.5px dashed var(--border-strong); border-radius: 6px; padding: 8px; text-align: center; font-size: 11px; color: var(--text-soft); margin-top: auto;">+ 拖入課程</div>
    </div>
  </div>`;
}).join('');
document.getElementById('terms').innerHTML = html;

function escapeHtml(value) {
  // Predictions strings come from the server payload (course names,
  // teacher names, reason labels); escape them before stitching into
  // ``innerHTML`` so a stray "<" in a course title doesn't break the
  // chip layout.
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const predictionsHtml = (payload.predictions || []).map(c => {
  const cat = categoryMap[c.category] !== undefined ? categoryMap[c.category] : 0;
  const reason = c.reason ? `<span class="meta" style="color: var(--text-soft); font-size: 10px;">${escapeHtml(c.reason)}</span>` : '';
  return `<div class="course-chip course-c${cat} group" style="width: 140px; background: var(--bg-elevated); border: 1px solid var(--border);" draggable="true" ondragstart="dragStart(event)" data-anchor="${escapeHtml(c.code)}">
    <button class="absolute -top-1.5 -right-1.5 w-4 h-4 rounded-full bg-red-500 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity z-10 hover:bg-red-600 shadow-sm" style="font-size: 10px;" onclick="removeCourse(event, this)">✕</button>
    <span class="font-medium hover:underline cursor-pointer" onclick="goToReview('${escapeHtml(c.code)}')">${escapeHtml(c.name)}</span>
    <span class="meta">${escapeHtml(c.code)} ${c.is_required ? '· 必修' : ''}</span>
    ${reason}
  </div>`;
}).join('');
document.getElementById('predictions').innerHTML = predictionsHtml;

let draggedEl = null;
window.dragStart = function(e) {
  draggedEl = e.currentTarget;
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', e.currentTarget.dataset.anchor);
};
window.dragOver = function(e) {
  e.preventDefault();
};
window.drop = function(e) {
  e.preventDefault();
  if (draggedEl) {
    let container = e.currentTarget;
    let placeholder = container.querySelector('div[style*="dashed"]');
    if (placeholder) {
      container.insertBefore(draggedEl, placeholder);
    } else {
      container.appendChild(draggedEl);
    }
    drawLines();
  }
};

window.removeCourse = function(e, btn) {
  e.stopPropagation();
  const chip = btn.closest('.course-chip');
  if (chip) {
    document.getElementById('predictions').appendChild(chip);
    drawLines();
  }
};

window.goToReview = function(code) {
  window.open(`/reviews/${code}/`, '_blank');
};

function drawLines() {
  const svg = document.getElementById('prereq-svg');
  if (!svg) return;
  const root = svg.parentElement.getBoundingClientRect();
  svg.setAttribute('width', root.width);
  svg.setAttribute('height', root.height);
  
  const termNodes = Array.from(document.querySelectorAll('.term-body'));
  function getTermIndex(el) {
    const termBody = el.closest('.term-body');
    return termNodes.indexOf(termBody);
  }

  function pos(anchor, side='right') {
    const el = document.querySelector(`#terms [data-anchor="${anchor}"]`);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: side==='right' ? r.right - root.left : r.left - root.left,
             y: r.top + r.height/2 - root.top };
  }
  
  const pairs = [];
  const allCourses = [];
  Object.values(currentPlan).forEach(list => allCourses.push(...list));
  (payload.predictions || []).forEach(c => allCourses.push(c));
  
  allCourses.forEach(c => {
      if (c.prereqs && c.prereqs.length > 0) {
          c.prereqs.forEach(pre => {
              pairs.push([pre, c.code]);
          });
      }
  });

  document.querySelectorAll('.prereq-warning').forEach(el => el.remove());

  let svgHtml = '';
  pairs.forEach(([a,b]) => {
    const elA = document.querySelector(`#terms [data-anchor="${a}"]`);
    const elB = document.querySelector(`#terms [data-anchor="${b}"]`);
    if (!elA || !elB) return;
    
    const idxA = getTermIndex(elA);
    const idxB = getTermIndex(elB);
    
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
    svgHtml += `<path d="M ${A.x} ${A.y} C ${A.x+dx} ${A.y}, ${B.x-dx} ${B.y}, ${B.x} ${B.y}" stroke="${color}" stroke-width="1.5" fill="none" stroke-dasharray="3 3" opacity="0.85"/>`;
    svgHtml += `<circle cx="${A.x}" cy="${A.y}" r="3" fill="${color}"/>`;
    svgHtml += `<circle cx="${B.x}" cy="${B.y}" r="3" fill="${color}"/>`;
  });
  svg.innerHTML = svgHtml;
}

requestAnimationFrame(drawLines);
