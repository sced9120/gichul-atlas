/**
 * layout.mjs — 미리보기(paper.mjs)와 한글 파일(exam-hwpx.mjs)이 같은 규칙으로 선택지를 배치하게 하는 한 곳.
 * 수능 시험지처럼 선택지가 짧으면 ①~⑤를 한 줄에 5개로, 길면 기존 3열 표 또는 세로 목록으로.
 */

// 한 칸(5등분) 안에 번호 ①(약 1400)과 내용이 들어가는 폭 (HWP 단위, 10pt 글자 = 약 1000)
export const ROW5_MAX = 3400;

const textWidth = t => [...String(t)].reduce((a, c) => a + (/[ㄱ-힣]/.test(c) ? 1000 : /\s/.test(c) ? 300 : 560), 0);
export const choiceWidth = runs => (runs || []).reduce((a, r) => a + (r.eq != null || r.img != null ? (r.w ?? 1500) : textWidth(r.t ?? '')), 0);

/** 'row5' | 'grid3' | 'list' | null(선택지 없음) */
export function choiceLayoutOf(p) {
  if (!p.choiceRuns) return null;
  if (Math.max(...p.choiceRuns.map(choiceWidth)) <= ROW5_MAX) return 'row5';
  return p.choiceLayout === 'grid3' ? 'grid3' : 'list';
}
