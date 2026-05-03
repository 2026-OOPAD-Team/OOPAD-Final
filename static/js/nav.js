// Shared nav helper used by static (non-React) pages.
// window.renderNav(activeId, mountSelector)
window.renderNav = function (activeId, mountSelector) {
  const items = [
    { id:'search',    href:'search.html',     label:'課程搜尋' },
    { id:'planner',   href:'planner.html',    label:'我的課表' },
    { id:'graduation',href:'graduation.html', label:'畢業規劃' },
    { id:'reviews',   href:'reviews.html',    label:'課程評價' },
    { id:'settings',  href:'#',               label:'個人化' },
  ];
  const mount = document.querySelector(mountSelector || '#nav-bar');
  if (!mount) return;
  mount.innerHTML = `
    <nav class="nav-bar">
      <div class="flex items-center gap-2 mr-6">
        <div class="w-7 h-7 rounded-md flex items-center justify-center" style="background: var(--primary-700); color:#fff; font-weight:700; font-size:13px;">排</div>
        <span class="font-semibold text-[14px]">智慧排課</span>
        <span class="text-[11px] hidden md:inline" style="color: var(--text-soft); font-family: var(--font-mono); margin-left: 4px;">NTNU CSIE</span>
      </div>
      <div class="flex items-center gap-1 flex-1">
        ${items.map(i => `<a class="nav-link" data-active="${i.id===activeId}" href="${i.href}">${i.label}</a>`).join('')}
      </div>
      <div class="flex items-center gap-2">
        <button class="btn btn-ghost btn-sm hot" data-hot="bell-notif">${window.icon('bell','w-5 h-5')}</button>
        <span class="avatar avatar-sm">王</span>
      </div>
    </nav>`;
};
