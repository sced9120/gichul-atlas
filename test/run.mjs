// Node에서 브라우저 조립기를 그대로 돌려 보는 테스트.
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import JSZip from 'jszip';
import { buildExamHwpx } from '../site/js/exam-hwpx.mjs';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const template = await readFile(join(root, 'site/templates/exam-2col.hwpx'));
const style = JSON.parse(await readFile(join(root, 'site/templates/exam-2col.json'), 'utf8'));
const problems = JSON.parse(await readFile(join(root, 'out/test-data/problems.json'), 'utf8'));

const t0 = performance.now();
const bytes = await buildExamHwpx({
  JSZip, template, style, problems,
  loadImage: p => readFile(join(root, 'out/test-data', p)),
  options: { title: '공통수학2 기출 문항지 (도형의 방정식·집합)' },
});
await mkdir(join(root, 'out'), { recursive: true });
await writeFile(join(root, 'out/exam.hwpx'), bytes);
console.log(`exam.hwpx ${bytes.length} bytes, ${(performance.now() - t0).toFixed(0)} ms`);

// 줄 배치 정보가 남으면 한글이 "손상·변조" 경고를 띄운다 (2026-11-28 사고) — 남아 있으면 실패.
{
  const z = await JSZip.loadAsync(bytes);
  const sec = await z.file('Contents/section0.xml').async('string');
  if (/linesegarray/.test(sec)) { console.error('실패: section0.xml 에 linesegarray 가 남아 있음'); process.exit(1); }
  console.log('줄 배치 정보 없음 확인');
}

// 시험지 미리보기(수능 시험지 모양): 한 쪽 4문항·정답 쪽이 만들어지는지
{
  const { sheetHtml, singleHtml } = await import('../site/js/paper.mjs');
  const ctx = { runs: r => (r || []).map(x => x.t ?? x.eq ?? '').join(''), esc: s => String(s), data: '/data/math/' };
  const html = sheetHtml(problems.slice(0, 3), { title: '시험', includeAnswers: true, ...ctx });
  const blks = (html.match(/class="pp-blk"/g) || []).length, pages = (html.match(/class="pp-page"/g) || []).length;
  if (blks !== 3 || pages !== 2 || !html.includes('수학 영역') || !html.includes('정답')) { console.error('실패: 시험지 미리보기', blks, pages); process.exit(1); }
  if (!singleHtml(problems[0], 1, ctx).includes('pp-one')) { console.error('실패: 단일 문항 미리보기'); process.exit(1); }
  console.log('시험지 미리보기 확인');
}

// 글꼴: 본문 글자 모양이 HY신명조(5), 제목 글자 모양이 HY헤드라인M(6)으로 바뀌었는지, 수식은 KaTeX 로 모두 그려지는지
{
  const z = await JSZip.loadAsync(bytes);
  const hd = await z.file('Contents/header.xml').async('string');
  const face = id => (hd.match(new RegExp(`<hh:charPr id="${id}"[^>]*>[\\s\\S]*?<hh:fontRef hangul="(\\d+)"`)) || [])[1];
  if (face(18) !== '5' || face(19) !== '5' || face(8) !== '6') { console.error('실패: 수능 글꼴 적용', face(18), face(19), face(8)); process.exit(1); }
  console.log('수능 글꼴 확인');
  const katex = (await import('katex')).default;
  const all = JSON.parse(await readFile(join(root, 'site/data/math/problems.json'), 'utf8'));
  let n = 0;
  for (const q of all) for (const r of [...(q.stemRuns || []), ...(q.choiceRuns || []).flat()])
    if (r.tex != null) { try { katex.renderToString(r.tex, { throwOnError: true, strict: 'ignore' }); n++; } catch (e) { console.error('실패: 수식', q.id, r.tex, e.message); process.exit(1); } }
  console.log(`수식 ${n}개 KaTeX 확인`);
}

// 그림: imgClip·imgDim 은 픽셀×75, 화면 너비는 한 단을 넘지 않는다 (넘기거나 화면 크기로 적으면 한글에서 그림이 크게 잘려 보였다)
{
  const all = JSON.parse(await readFile(join(root, 'site/data/math/problems.json'), 'utf8'));
  const fig = all.filter(q => q.figure).slice(0, 3);
  const zz = await JSZip.loadAsync(await buildExamHwpx({ JSZip, template, style, problems: fig, loadImage: f => readFile(join(root, 'site/data/math', f)), options: { title: 't', includeAnswers: false, sort: false } }));
  const sec = await zz.file('Contents/section0.xml').async('string');
  const pics = [...sec.matchAll(/<hp:curSz width="(\d+)" height="\d+"\/>[\s\S]*?<hp:imgClip left="0" right="(\d+)" top="0" bottom="(\d+)"\/>/g)];
  if (pics.length !== fig.length) { console.error('실패: 그림 개수', pics.length, fig.length); process.exit(1); }
  pics.forEach((m, i) => {
    const [pw, ph] = fig[i].figureSize;
    if (+m[2] !== pw * 75 || +m[3] !== ph * 75 || +m[1] > style.blockWidth) { console.error('실패: 그림 자르기·너비', fig[i].id, m.slice(1)); process.exit(1); }
  });
  console.log(`그림 ${pics.length}개 자르기·너비 확인`);
}

// 문장 속 도형 기호: 한글 파일에 글자 취급 그림으로 들어가고 그림 파일도 함께 담긴다
{
  const z = await JSZip.loadAsync(bytes);
  const sec = await z.file('Contents/section0.xml').async('string');
  const icons = problems.flatMap(p => (p.stemRuns || []).filter(r => r.img != null));
  if (!icons.length || !icons.every(r => r.h > 0 && sec.includes(`<hp:sz width="${r.w}" widthRelTo="ABSOLUTE" height="${r.h}"`))) { console.error('실패: 도형 기호'); process.exit(1); }
  console.log(`도형 기호 ${icons.length}개 확인`);
}
