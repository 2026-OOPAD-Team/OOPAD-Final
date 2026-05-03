// Shared mock data for the Smart Course Scheduling System
// All Traditional Chinese, NTNU CSIE flavored.

window.MOCK = (function () {
  const days = ['一', '二', '三', '四', '五'];
  const dayEn = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'];
  // 15 periods (節次) per NTNU schedule
  const periods = ['1','2','3','4','5','6','7','8','9','10','A','B','C','D','E'];

  // helper: build a slot {d, p[]}  d = day index 0-4, p = period indices
  const slot = (d, ps) => ({ d, p: ps });

  const courses = [
    { id:'CSIE2110', name:'資料結構', teacher:'張教授',  credits:3, dept:'資工系', cat:'必修',
      slots:[slot(1,[2,3]), slot(3,[2,3])],
      rating:{teach:4.6, content:4.5, workload:3.2, grade:4.1}, aplus:42, enrolled:78, cap:80,
      classroom:'公館 S101' },
    { id:'CSIE2120', name:'演算法概論', teacher:'王副教授',credits:3, dept:'資工系', cat:'必選',
      slots:[slot(0,[5,6]), slot(2,[5,6])],
      rating:{teach:4.4, content:4.7, workload:2.5, grade:3.6}, aplus:28, enrolled:65, cap:70,
      classroom:'公館 S202' },
    { id:'CSIE3170', name:'機器學習導論', teacher:'李教授', credits:3, dept:'資工系', cat:'選修',
      slots:[slot(1,[6,7,8])],
      rating:{teach:4.7, content:4.8, workload:3.4, grade:4.2}, aplus:55, enrolled:120, cap:120,
      classroom:'公館 S301', hot:true },
    { id:'CSIE2030', name:'離散數學', teacher:'陳教授', credits:3, dept:'資工系', cat:'必修',
      slots:[slot(0,[2,3]), slot(2,[2,3])],
      rating:{teach:4.0, content:4.2, workload:3.8, grade:3.4}, aplus:18, enrolled:90, cap:100 },
    { id:'MATH1010', name:'線性代數', teacher:'蔡副教授', credits:3, dept:'數學系', cat:'必修',
      slots:[slot(3,[5,6,7])],
      rating:{teach:3.8, content:4.3, workload:4.1, grade:3.0}, aplus:12, enrolled:55, cap:60 },
    { id:'CSIE3110', name:'作業系統', teacher:'林教授', credits:3, dept:'資工系', cat:'必修',
      slots:[slot(1,[5,6]), slot(3,[5,6])],
      rating:{teach:4.3, content:4.5, workload:3.9, grade:3.4}, aplus:22, enrolled:88, cap:90 },
    { id:'CSIE3220', name:'計算機網路', teacher:'吳教授', credits:3, dept:'資工系', cat:'必選',
      slots:[slot(2,[8,9,10])],
      rating:{teach:4.1, content:4.4, workload:3.0, grade:3.7}, aplus:31, enrolled:62, cap:70 },
    { id:'CSIE3210', name:'資料庫系統', teacher:'郭教授', credits:3, dept:'資工系', cat:'選修',
      slots:[slot(0,[8,9]), slot(2,[8,9])],
      rating:{teach:4.5, content:4.6, workload:3.1, grade:3.9}, aplus:36, enrolled:74, cap:80 },
    { id:'GEAI1001', name:'藝術與生活', teacher:'蘇老師', credits:2, dept:'通識', cat:'通識:藝術',
      slots:[slot(2,[6,7])],
      rating:{teach:4.8, content:4.1, workload:2.0, grade:4.6}, aplus:68, enrolled:45, cap:50 },
    { id:'GEPH1003', name:'西洋哲學史', teacher:'梁教授', credits:2, dept:'通識', cat:'通識:人文',
      slots:[slot(3,[3,4])],
      rating:{teach:4.2, content:4.4, workload:3.2, grade:3.8}, aplus:24, enrolled:38, cap:50 },
    { id:'GETW1102', name:'臺灣文學概論', teacher:'許老師', credits:2, dept:'通識', cat:'通識:人文',
      slots:[slot(1,[8,9])],
      rating:{teach:4.4, content:4.3, workload:2.4, grade:4.2}, aplus:48, enrolled:42, cap:50 },
    { id:'GEEV2001', name:'環境永續發展', teacher:'黃副教授', credits:2, dept:'通識', cat:'通識:社會',
      slots:[slot(0,[6,7])],
      rating:{teach:4.0, content:4.0, workload:2.5, grade:4.0}, aplus:40, enrolled:55, cap:60 },
    { id:'CSIE4130', name:'人工智慧', teacher:'李教授', credits:3, dept:'資工系', cat:'選修',
      slots:[slot(0,[10,'A','B']), slot(4,[3,4])],
      rating:{teach:4.6, content:4.9, workload:3.6, grade:4.0}, aplus:39, enrolled:96, cap:100, hot:true },
    { id:'CSIE3140', name:'軟體工程', teacher:'周副教授', credits:3, dept:'資工系', cat:'選修',
      slots:[slot(2,[3,4]), slot(4,[3,4])],
      rating:{teach:4.0, content:4.2, workload:3.3, grade:3.6}, aplus:25, enrolled:50, cap:60 },
    { id:'MATH2030', name:'機率論', teacher:'范老師', credits:3, dept:'數學系', cat:'必修',
      slots:[slot(1,[3,4]), slot(3,[3,4])],
      rating:{teach:3.9, content:4.1, workload:3.7, grade:3.2}, aplus:15, enrolled:48, cap:60 },
    { id:'CSIE4280', name:'分散式系統', teacher:'鄭教授', credits:3, dept:'資工系', cat:'選修',
      slots:[slot(1,['A','B','C'])],
      rating:{teach:4.2, content:4.6, workload:3.8, grade:3.7}, aplus:20, enrolled:40, cap:50 },
    { id:'GEMU1004', name:'流行音樂賞析', teacher:'柯老師', credits:2, dept:'通識', cat:'通識:藝術',
      slots:[slot(4,[6,7])],
      rating:{teach:4.7, content:4.0, workload:1.8, grade:4.7}, aplus:72, enrolled:60, cap:60 },
    { id:'CSIE4520', name:'計算機圖學', teacher:'楊副教授', credits:3, dept:'資工系', cat:'選修',
      slots:[slot(3,[8,9,10])],
      rating:{teach:4.1, content:4.4, workload:3.5, grade:3.8}, aplus:26, enrolled:35, cap:50 },
  ];

  // student's current locked-in courses (already enrolled)
  const enrolled = ['CSIE2110','CSIE2120','MATH1010'];

  // graduation requirements (multi-identity)
  const grad = [
    { id:'main', name:'主修 · 資工系', complete:90, total:128, color:'primary',
      categories:[
        { name:'必修', got:42, need:48 },
        { name:'必選', got:18, need:24 },
        { name:'選修', got:24, need:30 },
        { name:'通識', got:6,  need:18, overlap:2 },
      ] },
    { id:'double', name:'雙主修 · 數學系', complete:50, total:72, color:'primary',
      categories:[
        { name:'必修', got:24, need:36 },
        { name:'必選', got:14, need:18 },
        { name:'選修', got:12, need:18, overlap:6 },
      ] },
    { id:'minor', name:'學程 · AI 跨域', complete:12, total:18, color:'accent',
      categories:[
        { name:'核心', got:6, need:6 },
        { name:'進階', got:6, need:12, overlap:3 },
      ] },
  ];

  // reviews for course detail page
  const reviewsForCS2110 = [
    { author:'匿名學長', semester:'112-1', sem:'去年', likes:34, comments:5,
      sections:{
        content:'從 array 一路講到紅黑樹，內容紮實，每章都有對應演算法視覺化動畫。',
        teaching:'張教授講課速度偏快但條理分明；題目會用白板現場推導。',
        material:'課本 CLRS 第 3 版，搭配教授自製講義效果最好。',
        homework:'每兩週一次 programming HW，C++ 為主。期中期末紙筆考。',
        grade:'HW 30% / 期中 30% / 期末 35% / 出席 5%',
        verdict:'強烈推薦，是大二最值得認真上的課之一。' } },
    { author:'王小明', semester:'112-2', sem:'本學期', likes:21, comments:2,
      sections:{
        content:'比預期還難，大量遞迴與圖論題目。',
        teaching:'教授肯花時間在 office hour，問問題很有耐心。',
        material:'講義充足，但建議搭配 Leetcode 同步刷題。',
        homework:'HW 寫起來時間可觀，但教得到的都會考。',
        grade:'整體與課程大綱一致，無加分機制。',
        verdict:'認真上會學到東西，混過去就完蛋。' } },
    { author:'匿名同學', semester:'111-1', sem:'前年', likes:14, comments:1,
      sections:{
        content:'內容偏典型 DS course，除了基礎容器外加了一些 advanced topics（B-Tree、skip list）。',
        teaching:'板書清楚，講話有口頭禪但不會干擾理解。',
        material:'指定 textbook 必讀，影印本網路上找得到。',
        homework:'4 次 HW + 1 次 final project（小型 KV store）。',
        grade:'平均給分相當寬，A+ 約 35–40%。',
        verdict:'喜歡寫 code 的人會覺得有趣，討厭程式的人會覺得地獄。' } },
  ];

  // grade distribution
  const gradeDist = {
    '113-1': { 'A+':28, 'A':22, 'B+':14, 'B':10, 'C+':6, 'C':4, 'D':3, 'F':1 },
    '112-2': { 'A+':24, 'A':25, 'B+':16, 'B':12, 'C+':8, 'C':5, 'D':3, 'F':2 },
    '112-1': { 'A+':30, 'A':24, 'B+':12, 'B':9, 'C+':5, 'C':3, 'D':2, 'F':1 },
  };

  return { days, dayEn, periods, courses, enrolled, grad, reviewsForCS2110, gradeDist };
})();

// helpers used across pages
window.MOCK_HELPERS = {
  byId: (id) => window.MOCK.courses.find(c => c.id === id),
  isConflict: (a, b) => {
    for (const sa of a.slots) for (const sb of b.slots) {
      if (sa.d !== sb.d) continue;
      const overlap = sa.p.some(p => sb.p.includes(p));
      if (overlap) return true;
    }
    return false;
  },
  fmtSlots: (course) => course.slots.map(s =>
    `週${window.MOCK.days[s.d]} ${s.p[0]}${s.p.length>1 ? '–'+s.p[s.p.length-1] : ''}節`
  ).join('、'),
  // averages 4 dims to 0..5
  avgRating: (r) => ((r.teach + r.content + (5 - r.workload + r.workload) + r.grade) / 4),
};
