/** The phone's flow deck, ported from v1 (`module_settings/control_render.py` `_phone_flow`, #715): the wide diagram
 *  does not fit a phone, so each file gets its own picture (what feeds it above, the file, the boards that read it
 *  below) and the pictures sit side by side in one swiped strip. The names above it jump to one.
 */
import { useRef, useState, type ReactNode } from 'react';

import { phoneSlides, wrapLabel, type Flow, type PhoneSlide } from './flow';

// v1's canvas: its width, the source chip's box, the board chip's box; a line's height, a chip's padding, the gap.
const PW = 358, PSX = 6, PSW = 150, PBX = 166, PBW = 186, PLH = 13, PPAD = 12, PGAP = 6, FH = 44;

function chip(key: string, x: number, y: number, w: number, lines: string[], cls: string): [ReactNode, number] {
  const h = PLH * lines.length + PPAD;
  return [
    <g key={key}>
      <rect x={x} y={y} rx={7} width={w} height={h} className={cls} />
      <text y={y + PLH + 1} className="pt">{lines.map((line, i) => <tspan key={i} x={x + 9} dy={i ? PLH : 0}>{line}</tspan>)}</text>
    </g>,
    h,
  ];
}

function Slide({ slide, empty }: { slide: PhoneSlide; empty: string }) {
  const stroke = { stroke: slide.colour };
  const parts: ReactNode[] = [];
  const sources = slide.sources.length ? slide.sources : [empty];
  let y = 0;
  const srcMid: number[] = [];
  sources.forEach((s, i) => {
    const [node, h] = chip(`s${i}`, PSX, y, PSW, wrapLabel(s, 20), 'psrc');
    parts.push(node);
    srcMid.push(y + h / 2);
    y += h + PGAP;
  });
  const fy = y + 16, fx = PW / 2, st = PSX + PSW + 10;
  // one trunk, not a fan: a fan of curves across 358 px crosses its own chips
  srcMid.forEach((m, i) => parts.push(<path key={`sl${i}`} d={`M${PSX + PSW} ${m} H ${st}`} className="pe" style={stroke} />));
  parts.push(<path key="st" d={`M${st} ${srcMid[0]} V ${srcMid[srcMid.length - 1]} C ${st} ${fy - 6}, ${fx - 36} ${fy - 10}, ${fx - 36} ${fy}`} className="pe" style={stroke} />);

  y = fy + FH + 22;
  const bt = PBX - 18;
  const mids: number[] = [];
  const boards: ReactNode[] = [];
  slide.boards.forEach((b, i) => {
    const lines = b.own ? [wrapLabel(b.name, 28, 1)[0], wrapLabel(`\u2192 ${b.own}`, 28, 1)[0]] : wrapLabel(b.name, 28);
    const [node, h] = chip(`b${i}`, PBX, y, PBW, lines, 'pbd');
    mids.push(y + h / 2);
    boards.push(<path key={`bl${i}`} d={`M${bt} ${y + h / 2} H ${PBX}`} className="pe" style={stroke} />, node);
    y += h + PGAP;
  });
  if (mids.length) parts.push(<path key="bt" d={`M${fx} ${fy + FH} C ${fx} ${mids[0] - 16}, ${bt} ${mids[0] - 20}, ${bt} ${mids[0]} V ${mids[mids.length - 1]}`} className="pe" style={stroke} />);
  else {
    const [node, h] = chip('none', PBX, y, PBW, ['no board yet'], 'pbd off');
    boards.push(node);
    y += h + PGAP;
  }
  parts.push(...boards);
  parts.push(
    <g key="file">
      <rect x={fx - 90} y={fy} rx={8} width={180} height={FH} className="pfn" style={stroke} />
      <text x={fx} y={fy + FH / 2 + 4} className="ptf">{wrapLabel(slide.name, 26, 1)[0]}</text>
    </g>,
  );
  const count = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;
  return (
    <section className="rc-pfslide" data-rc="phone-flow-slide">
      <div className="rc-pfhead">
        <i style={{ background: slide.colour }} />
        <b>{slide.name}</b>
        <span>{count(slide.sources.length, 'source')} · {count(slide.boards.length, 'board')}</span>
      </div>
      <svg className="rc-pflow" viewBox={`0 0 ${PW} ${Math.ceil(y)}`} role="img" aria-label={`${slide.name}: what it is made from and which boards read it`}>{parts}</svg>
    </section>
  );
}

export function PhoneFlow({ flow, title }: { flow: Flow; title: string }) {
  const deck = useRef<HTMLDivElement>(null);
  const [on, setOn] = useState(0);
  const slides = phoneSlides(flow);
  const jump = (i: number) => {
    const d = deck.current!;
    const s = d.children[i] as HTMLElement;
    // by the rectangles: offsetLeft is read against the offset parent, not the strip's content
    d.scrollTo({ left: d.scrollLeft + s.getBoundingClientRect().left - d.getBoundingClientRect().left, behavior: 'smooth' });
    setOn(i);
  };
  return (
    <div className="rc-flow-phone" data-rc="phone-flow">
      <p className="rc-setting-about">On a phone, one file at a time instead of the wide diagram: swipe sideways for the next file, or press a name.</p>
      <div className="rc-pftabs">
        {slides.map((s, i) => (
          <button type="button" key={s.name} className="rc-pftab" aria-pressed={i === on} style={{ borderLeftColor: s.colour }} onClick={() => jump(i)}>{s.name}</button>
        ))}
      </div>
      <div className="rc-pfdeck" ref={deck} role="group" aria-label={`${title}: one picture a file`}>
        {slides.map((s) => <Slide key={s.name} slide={s} empty="built here" />)}
      </div>
    </div>
  );
}
