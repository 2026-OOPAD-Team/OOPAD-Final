const payloadText = document.getElementById('planner-payload') ? document.getElementById('planner-payload').textContent : '{}';
let payload = { semesters: [], predictions: [], current_plan: {} };
try { payload = JSON.parse(payloadText); } catch(e) {}
const categoryMap = { "必修": 0, "通識": 1, "必選": 2, "選修": 3 };
const sems = payload.semesters || ['大一上', '大一下', '大二上', '大二下', '大三上', '大三下', '大四上', '大四下'];

let allCourses = [];
sems.forEach((s, i) => {
  const plan = payload.current_plan[String(i)] || [];
  plan.forEach(c => allCourses.push({...c, termIndex: i}));
});
let predictions = payload.predictions || [];

function render() {
  let html = '';
  sems.forEach((s, i) => {
    let cs = allCourses.filter(c => c.termIndex === i);
    let cr = cs.reduce((a, b) => a + (b.credits||0), 0);
    let current = (i === 3); 
    html += `
      <div class="app-card p-3" ${current ? 'style="box-shadow: 0 0 0 2px var(--primary-500)"' : ''}>
        <div class="flex items-baseline justify-between mb-2">
          <p class="text-[13px] font-semibold">${s}</p>
          <span class="text-[10.5px] font-mono" style="color: var(--text-muted)">${cs.length}門 · ${cr}學分</span>
        </div>
        <div class="flex flex-wrap gap-1.5">
          ${cs.map(c => {
             let cat = categoryMap[c.category] !== undefined ? categoryMap[c.category] : 0;
             return `<span class="course-c${cat}" style="font-size:11.5px; padding:5px 8px; border-radius:5px; cursor:pointer;" onclick="openMoveModal('${c.code}')">${c.name} ✏</span>`;
          }).join('')}
          <button class="chip" style="border-style: dashed;" onclick="openAddModal(${i})">+</button>
        </div>
      </div>
    `;
  });
  document.getElementById('terms').innerHTML = html;
}

function openMoveModal(code) {
  let c = allCourses.find(x => x.code === code) || predictions.find(x => x.code === code);
  if (!c) return;
  document.getElementById('m-name').innerText = `為「${c.name}」選擇學期`;
  let modalHtml = '';
  sems.forEach((s, i) => {
     let isCurrent = (c.termIndex === i);
     modalHtml += `<div class="term-pick-cell" ${isCurrent ? 'data-state="done"' : ''} onclick="${isCurrent ? '' : `moveCourse('${c.code}', ${i})`}"><p class="text-[12px] font-medium">${s}</p><p class="text-[10px]" style="color:var(--text-muted)">${isCurrent ? '目前位於此' : '移至此學期'}</p></div>`;
  });
  document.getElementById('m-options').innerHTML = modalHtml;
  document.getElementById('modal').style.display='flex';
}

function openAddModal(termIndex) {
  document.getElementById('m-name').innerText = "點擊推薦課程新增至 " + sems[termIndex];
  let modalHtml = '';
  predictions.forEach(c => {
     modalHtml += `<div class="term-pick-cell" onclick="addCourse('${c.code}', ${termIndex})"><p class="text-[12px] font-medium">${c.name}</p><p class="text-[10px]" style="color:var(--text-muted)">${c.code} · ${c.is_required ? '必修' : '推薦'}</p></div>`;
  });
  if(predictions.length === 0) modalHtml = '<p class="text-[12px] p-2 text-slate-500">目前沒有推薦課程。</p>';
  document.getElementById('m-options').innerHTML = modalHtml;
  document.getElementById('modal').style.display='flex';
}

function moveCourse(code, newTerm) {
  let c = allCourses.find(x => x.code === code);
  if(c) {
     c.termIndex = newTerm;
  } else {
     let pIdx = predictions.findIndex(x => x.code === code);
     if(pIdx !== -1) {
         let p = predictions[pIdx];
         p.termIndex = newTerm;
         allCourses.push(p);
         predictions.splice(pIdx, 1);
     }
  }
  document.getElementById('modal').style.display='none';
  render();
}

window.openMoveModal = openMoveModal;
window.openAddModal = openAddModal;
window.moveCourse = moveCourse;
window.addCourse = moveCourse; // reuse logic

render();
