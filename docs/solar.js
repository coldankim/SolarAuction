// 여러 화면이 같이 쓰는 표시 함수: 면적(㎡·평), 용도지역 가능/조건부/불가 구분, 물건 종합 판정
// 용도지역 목록은 landuse.py 의 EXCLUDE·CONDITIONAL·FAVORABLE, server/solar_lib.php 와 같아야 한다 (바꾸면 셋 다)
(function () {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (v, d) => v.toLocaleString("ko-KR", { maximumFractionDigits: d });
  // 1평 = 400/121㎡. 작은 면적은 소수 한 자리
  const pyeong = m2 => { const p = m2 * 121 / 400; return n(p, p < 100 ? 1 : 0); };
  // 660 → "660㎡(200평)"
  const areaText = m2 => +m2 > 0 ? `${n(+m2, 2)}㎡(${pyeong(+m2)}평)` : "";
  // 법원 자료처럼 글 속에 있는 "660㎡" 뒤에 평을 붙인다
  const areaAddPy = s => String(s ?? "").replace(/(\d[\d,]*(?:\.\d+)?)\s*㎡(?!\s*\()/g, (m, v) => {
    const x = Number(v.replace(/,/g, "")); return x > 0 ? `${m}(${pyeong(x)}평)` : m; });

  // [이름에 들어가는 글자, 이유]
  const NO = [["개발제한구역", "그린벨트"], ["자연환경보전지역", "자연환경 보전"], ["공익용산지", "보전산지"], ["농업진흥구역", "우량농지 보전"],
    ["상수원보호구역", "상수원 보호"], ["문화유산구역", "문화유산 보호"], ["문화재구역", "문화유산 보호"], ["문화유산보호구역", "문화유산 보호"],
    ["문화재보호구역", "문화유산 보호"], ["습지보호지역", "습지 보호"], ["생태ㆍ경관보전지역", "생태 보전"], ["생태·경관보전지역", "생태 보전"],
    ["야생생물보호구역", "야생생물 보호"], ["백두대간보호지역", "백두대간 보호"]];
  const MAYBE = [["임업용산지", "산지 규제 확인"], ["농업보호구역", "농지 규제 확인"], ["보전관리지역", "조례·허가 면적 확인"], ["보전녹지지역", "조례·허가 면적 확인"],
    ["생산녹지지역", "조례·허가 면적 확인"], ["자연녹지지역", "조례·허가 면적 확인"], ["농림지역", "농지·산지 규제 확인"], ["비행안전", "높이 제한·군 협의"],
    ["군사시설보호", "군 협의"], ["통제보호구역", "군 협의"], ["제한보호구역", "군 협의"], ["개발행위허가제한지역", "허가 제한 중, 기간 확인"],
    ["역사문화환경보존지역", "문화유산 협의"], ["경관지구", "경관 기준 확인"], ["수변구역", "수질 규제 확인"], ["주거지역", "조례 확인"], ["상업지역", "조례 확인"],
    ["공업지역", "조례 확인"], ["도시개발구역", "개발계획 확인"], ["택지개발지구", "개발계획 확인"], ["공공주택지구", "개발계획 확인"],
    ["하천구역", "하천 점용 확인"], ["소하천구역", "하천 점용 확인"], ["토석채취제한지역", "산지 규제 확인"], ["특별대책지역", "환경 규제 확인"]];
  const YES = ["계획관리지역", "생산관리지역"];
  const find = (list, z) => list.find(x => z.includes(x[0]));
  const HEAD = { exclude: ["bad", "✕ 불가 추정", "아래 ✕ 지역 때문에 태양광 허가가 사실상 어렵습니다"],
    cond: ["warn", "△ 조건부", "아래 △ 항목을 시군에 확인해야 합니다"],
    pass: ["good", "○ 가능", "용도지역만 보면 막는 곳이 없습니다"] };
  // 용도지역·지구를 불가 / 확인 필요 / 가능 / 참고로 나눠 글자와 기호로 보여준다
  function zonesHtml(lu) {
    if (!lu || !(lu.zones || []).length) return "";
    const g = { no: [], maybe: [], yes: [], etc: [] };
    lu.zones.forEach(z => {
      const a = find(NO, z), b = !a && find(MAYBE, z);
      if (a) g.no.push([z, a[1]]); else if (b) g.maybe.push([z, b[1]]); else g[YES.includes(z) ? "yes" : "etc"].push([z]);
    });
    const row = (k, c, t) => g[k].length ? `<div class="zr ${c}"><span class="zk">${t}</span><span>${g[k].map(x =>
      `<span class="zn">${esc(x[0])}</span>${x[1] ? ` <small>(${esc(x[1])})</small>` : ""}`).join(", ")}</span></div>` : "";
    const h = HEAD[lu.grade];
    return `<div class="zbox">${h ? `<div class="zh ${h[0]}"><b>용도지역 ${h[1]}</b> <span>${h[2]}</span></div>` : ""}
      ${row("no", "bad", "✕ 불가")}${row("maybe", "warn", "△ 확인 필요")}${row("yes", "good", "○ 가능")}${row("etc", "", "참고")}</div>`;
  }
  // 물건 종합: 계통·용도·이격·임야를 합쳐 하나로 (solar_lib.php 의 sl_verdict 와 같은 기준)
  function itemVerdict(it) {
    const s = it.solar; if (!s) return null;
    const land = s.type === "토지", lu = (s.landuse || {}).grade, sb = (s.setback || {}).grade, bad = [], cond = [];
    if (it.forest) bad.push("임야(산지 규제)");
    if (s.grade === "fail") bad.push("계통 여유 부족"); else if (s.grade !== "good" && s.grade !== "ok") cond.push("계통 정보 없음");
    if (land) {
      if (lu === "exclude") bad.push(`용도지역(${(s.landuse.reasons || []).join(", ")})`); else if (lu !== "pass") cond.push(lu === "cond" ? `용도지역 확인(${(s.landuse.reasons || []).join(", ")})` : "용도지역 정보 없음");
      if (sb === "violate") bad.push("주거지 이격 미달"); else if (!["ok", "norule", "exempt"].includes(sb)) cond.push("이격 측정 전");
    }
    if (bad.length) return { grade: "bad", label: "✕ 불가 추정", why: bad };
    if (cond.length) return { grade: "warn", label: "△ 조건부", why: cond };
    return { grade: "good", label: "○ 가능 추정", why: [land ? "계통·용도지역·이격 1차 기준 통과" : "계통 1차 기준 통과 (지붕형)"] };
  }
  function verdictHtml(it) {
    const v = itemVerdict(it);
    return v ? `<div class="vline ${v.grade}"><b>태양광 ${v.label}</b> <span>${esc(v.why.join(" · "))}</span></div>` : "";
  }
  Object.assign(window, { pyeong, areaText, areaAddPy, zonesHtml, itemVerdict, verdictHtml });
})();
