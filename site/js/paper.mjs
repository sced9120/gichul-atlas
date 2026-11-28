/**
 * paper.mjs — 시험지 미리보기(수능 시험지 모양)를 HTML 문자열로 만든다.
 *
 * 한글 파일(exam-hwpx.mjs)과 같은 구성: 한 쪽 4문항(단마다 2문항), 가운데 단 구분선,
 * "N." 번호 + 발문 끝 [n점], 선택지(①~⑤), 문항 아래 출처 줄, 마지막에 정답.
 * 서버·AI 없이 브라우저에서 그린다. 수식·밑줄 변환은 호출하는 쪽(app.js)이 넘긴다.
 */

const MARK = ['①', '②', '③', '④', '⑤'];
export const PER_PAGE = 4;
const PER_COL = PER_PAGE / 2;
const SUBJECT = '수학 영역';

const fmtPts = n => (Math.round(n * 10) / 10).toString();

/** 문항 하나 (번호 no) */
export function problemHtml(p, no, { runs, esc, data }) {
  const src = `<div class="pp-src">출처 · ${esc(p.source)}</div>`;
  if (p.image) {
    return `<div class="pp-prob"><div class="pp-stem"><b class="pp-no">${no}.</b><span class="pp-pt">[${fmtPts(p.points)}점]</span></div>` +
      `<div class="pp-fig"><img src="${data}${esc(p.image)}" alt="문항 이미지" loading="lazy"></div>${src}</div>`;
  }
  const fig = p.figure ? `<div class="pp-fig"><img src="${data}${esc(p.figure)}" alt="문항 그림" loading="lazy"></div>` : '';
  let ch = '';
  if (p.choiceRuns) {
    const items = p.choiceRuns.map((r, k) => `<div class="pp-c"><span class="pp-m">${MARK[k]}</span>${runs(r)}</div>`).join('');
    ch = `<div class="pp-ch${p.choiceLayout === 'grid3' ? ' g3' : ''}">${items}</div>`;
  }
  return `<div class="pp-prob"><div class="pp-stem"><b class="pp-no">${no}.</b> ${runs(p.stemRuns)} <span class="pp-pt">[${fmtPts(p.points)}점]</span></div>${fig}${ch}${src}</div>`;
}

function answerText(p) {
  return p.type === '선택형' && p.answer >= 1 && p.answer <= 5 ? MARK[p.answer - 1] : (p.answer ?? '-');
}

/** 시험지 전체 미리보기: 쪽 목록. items = 순서대로 나열된 문항 */
export function sheetHtml(items, { title, includeAnswers, runs, esc, data, tools = false }) {
  if (!items.length) return '<div class="pv-empty">문항을 담으면 시험지가 여기에 쌓입니다.</div>';
  const pages = [];
  for (let s = 0; s < items.length; s += PER_PAGE) pages.push(items.slice(s, s + PER_PAGE));
  const total = pages.length + (includeAnswers ? 1 : 0);
  const head = n => n === 1
    ? `<header class="pp-top first"><span class="pp-exam">${esc(title)}</span><b class="pp-subj">${SUBJECT}</b></header>`
    : `<header class="pp-top"><span></span><b class="pp-subj sm">${SUBJECT}</b></header>`;
  const foot = n => `<footer class="pp-foot"><span>${SUBJECT}</span><b>${n}</b><span class="pp-of">${n} / ${total}</span></footer>`;

  const html = pages.map((page, pi) => {
    const cols = [page.slice(0, PER_COL), page.slice(PER_COL)].map((col, ci) =>
      `<div class="pp-col">${col.map((p, k) => {
        const idx = pi * PER_PAGE + ci * PER_COL + k;
        const t = tools ? `<div class="pp-tools" data-id="${esc(p.id)}"><button type="button" data-act="up" aria-label="앞으로">↑</button><button type="button" data-act="down" aria-label="뒤로">↓</button><button type="button" data-act="del" aria-label="시험지에서 빼기">×</button></div>` : '';
        return `<div class="pp-blk" data-pv="${idx}">${t}${problemHtml(p, idx + 1, { runs, esc, data })}</div>`;
      }).join('')}</div>`).join('');
    return `<div class="pp-wrap"><section class="pp-page" aria-label="${pi + 1}쪽">${head(pi + 1)}<div class="pp-cols">${cols}</div>${foot(pi + 1)}</section></div>`;
  });

  if (includeAnswers) {
    const lines = [];
    for (let i = 0; i < items.length; i += 5) {
      lines.push(`<div class="pp-ansrow">${items.slice(i, i + 5).map((p, k) => `<span>${i + k + 1}. <b>${answerText(p)}</b></span>`).join('')}</div>`);
    }
    pages.push(null);
    html.push(`<div class="pp-wrap"><section class="pp-page" aria-label="정답">${head(2)}<div class="pp-ans"><h3>정답</h3>${lines.join('')}</div>${foot(total)}</section></div>`);
  }
  return html.join('');
}

/** 고른 문항 하나만 크게 */
export function singleHtml(p, no, ctx) {
  return `<div class="pp-wrap"><section class="pp-page one"><div class="pp-one">${problemHtml(p, no, ctx)}</div></section></div>`;
}
