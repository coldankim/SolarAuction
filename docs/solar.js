// 여러 화면이 같이 쓰는 표시 함수: 면적(㎡·평), 용도지역·이격·조례 줄, 물건 종합 판정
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
  const HEAD = { exclude: ["bad", "1차 제외"], cond: ["warn", "조건부"], pass: ["good", "1차 통과"] };
  const box = (c, t) => `<span class="bx ${c}">${esc(t)}</span>`;
  const lb = t => `<b class="lb">${esc(t)}:</b> `;
  // 용도지역·지구: [1차 통과/조건부/1차 제외] 사유 → 다음 줄에 전체 목록 (✕ 불가, △ 확인 필요, ○ 가능, 나머지는 판정에 안 쓴 지역)
  function zonesHtml(lu, plain) {
    if (!lu || !(lu.zones || []).length) return "";
    const g = { no: [], maybe: [], yes: [], etc: [] };
    lu.zones.forEach(z => {
      const a = find(NO, z), b = !a && find(MAYBE, z);
      if (a) g.no.push([z, a[1]]); else if (b) g.maybe.push([z, b[1]]); else g[YES.includes(z) ? "yes" : "etc"].push([z]);
    });
    const h = HEAD[lu.grade] || ["", lu.label || "확인 필요"];
    const why = (lu.grade === "exclude" ? g.no : g.maybe).map(x => `${x[0]}(${x[1]})`).join(", ") || "막는 지역이 없습니다";
    const list = [["no", "bad", "✕ "], ["maybe", "warn", "△ "], ["yes", "good", "○ "], ["etc", "", ""]]
      .flatMap(([k, c, m]) => g[k].map(x => `<span class="zn ${c}">${m}${esc(x[0])}</span>`)).join(" · ");
    return `<div class="zones">${plain ? "" : lb("용도지역·지구")}${box(h[0], h[1])} <span class="rs">${esc(why)}</span><div class="zl">${list}</div></div>`;
  }
  // "8호 주거지 112m < 기준 200m" → [8호] 주거지 112m < 기준 200m
  function houseBox(s) {
    const c = s.grade === "violate" ? "bad" : s.grade === "ok" || s.grade === "norule" ? "good" : "", why = s.why || "";
    const m = why.match(/^(\d+호)\s+(.*)$/), none = why.match(/(\d+호) 이상 주거지 없음/);
    if (m) return `${box(c, m[1])} ${esc(m[2])}`;
    if (none) return `${box(c, none[1] + " 이상 없음")} 주변에 기준이 되는 주거지가 없습니다`;
    return `${s.grade === "norule" ? box(c, "기준 없음") : ""} ${esc(why)}`;
  }
  function setbackHtml(sb) {
    if (!sb) return "";
    let h = "";
    if (sb.why || sb.basis) h += `<div class="zones">${lb("이격(주거지 9.18 기준)")}${houseBox(sb)}${sb.grade === "violate" ? " → <b class=\"ex\">미달</b>" : sb.grade === "ok" ? " → <b class=\"chg\">충족</b>" : ""}${sb.nearestHouse != null ? ` · 가장 가까운 주택 ${sb.nearestHouse}m` : ""}${sb.basis ? ` · ${esc(sb.basis)}` : ""}</div>`;
    const b = sb.before, ch = sb.change || {};
    if (b) h += `<div class="zones">${lb("9.18 이전 기준")}${ch.code === "new" ? `<b class="chg">${esc(ch.label)}</b> · ` : ""}${b.why ? houseBox(b) : "주거 -"}${(b.roads || []).map(r =>
      ` · ${esc(r.kind)} ${r.d != null ? `${r.d}m` : "측정 못 함"}${r.m ? ` (기준 ${r.m}m${r.grade === "violate" ? " 미달" : ""})` : ""}`).join("")}${ch.uncertain ? " <i>(9.18 이후 조례가 개정돼 이전 기준이 다를 수 있음)</i>" : ""}</div>`;
    return h;
  }
  // 조례의 다른 기준을 중요한 것부터: 불가 → 경사·산지 → 관광지 등 이격(먼 것부터) → 9.18로 적용 안 되는 도로 이격은 맨 뒤
  function ordParts(others, forest) {
    const main = [], road = [];
    String(others || "").split(" · ").filter(Boolean).forEach((t, i) => {
      const isRoad = /도로|국도|지방도|군도|면도|이도|농도|차선|차로/.test(t);
      const rest = t.replace(/\([^)]*\)/g, "").split("·").some(w => !/도로|국도|지방도|군도|면도|이도|리도|농도|차선|차로/.test(w));
      if (isRoad && !rest) return road.push(t);
      const land = /임야|산지|산림/.test(t), m = Math.max(0, ...(t.match(/[\d,]+(?=m)/g) || []).map(x => +x.replace(/,/g, "")));
      const rank = land && forest ? 0 : /불가/.test(t) ? 1 : /경사/.test(t) || land ? 2 : 3;
      main.push({ t: isRoad ? `${t} (도로는 9.18로 적용 안 됨)` : t, rank, m, i });
    });
    main.sort((a, b) => a.rank - b.rank || b.m - a.m || a.i - b.i);
    return { main: main.map(x => x.t), road };
  }
  function ordHtml(o, forest) {
    if (!o || !(o.others || o.url)) return "";
    const p = ordParts(o.others, forest), out = [];
    if (p.main.length) out.push(`<b class="imp">${esc(p.main.join(" · "))}</b>`);
    if (o.change && o.change.length) out.push(`<b class="chg">9.18 완화: ${esc(o.change.join(", "))}</b>`);
    if (o.note) out.push(esc(o.note));
    if (p.road.length) out.push(`<i>${esc(p.road.join(" · "))} (9.18 시행령으로 적용 안 됨)</i>`);
    if (!o.others && o.status) out.unshift(esc(o.status));
    return `<div class="zones">${lb(`조례(${o.key || "-"}${o.enforce ? ` · ${o.enforce} 시행` : ""})`)}${out.join(" · ")}${o.url ? ` <a href="${esc(o.url)}" target="_blank" rel="noopener">원문 ↗</a>` : ""}</div>`;
  }
  // 물건 이름 앞: [토지]/[임야]/[지붕형] + 지목·용도
  function kindHtml(it) {
    const t = (it.solar || {}).type, u = it.usage || "", k = it.forest || u === "임야" ? "임야" : t || "";
    return `${k ? `<span class="bx kind k-${k === "임야" ? "f" : k === "지붕형" ? "r" : "l"}">${k}</span> ` : ""}${u && u !== k ? `<span class="bx">${esc(u)}</span> ` : ""}`;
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
  Object.assign(window, { pyeong, areaText, areaAddPy, zonesHtml, setbackHtml, ordHtml, ordParts, kindHtml, itemVerdict, verdictHtml });
})();
