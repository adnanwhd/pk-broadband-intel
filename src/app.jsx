// Pakistan broadband tracker. Reads data.json, which scraper.py rewrites every morning.
// After editing this file run: npm install && npm run build
{
const { useState, useEffect, useMemo } = React;

const TECHS = ['FTTH', 'DSL', 'Cable', 'FWA'];
const TECH_NAME = { FTTH: 'Fibre (FTTH)', DSL: 'DSL', Cable: 'Cable', FWA: 'Fixed wireless' };
const TECH_BG = { FTTH: 'bg-ftth', DSL: 'bg-dsl', Cable: 'bg-cable', FWA: 'bg-fwa' };
const TIERS = [['all', 'Any speed', 0, 1e9], ['u20', 'Under 20 Mbps', 0, 20], ['20', '20 to 50 Mbps', 20, 51], ['51', '51 to 99 Mbps', 51, 100], ['100', '100 Mbps and above', 100, 1e9]];
const n = (x) => Math.round(x).toLocaleString('en-US');
const short = (x) => x >= 1e6 ? (x / 1e6).toFixed(2) + 'M' : x >= 1e3 ? Math.round(x / 1e3) + 'K' : String(x);
const pct = (x, d = 1) => (x * 100).toFixed(d) + '%';
const MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
const month = (p) => `${MON[+p.slice(5, 7) - 1]} ${p.slice(0, 4)}`;
const day = (d) => `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`;
const clock = (t) => `${day(t)}, ${t.slice(11, 16)} PKT`;                       // stamps are written in Pakistan time
const safe = (u) => (/^https?:\/\//.test(u || '') ? u : null);
const Src = ({ url, children }) => safe(url) ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>;

function useSaved(key, start) {
  const [v, set] = useState(() => { try { return { ...start, ...JSON.parse(localStorage.getItem(key)) }; } catch { return start; } });
  useEffect(() => { try { localStorage.setItem(key, JSON.stringify(v)); } catch {} }, [v]);
  return [v, (patch) => set((o) => ({ ...o, ...patch }))];
}

// ---------------------------------------------------------------- numbers

function analyse(d) {
  const name = Object.fromEntries(d.operators.map((o) => [o.id, o.name]));
  const latest = {}, market = {};
  for (const s of d.subscribers) {
    const into = s.operator_id === 'market' ? market : (latest[s.operator_id] ??= {});
    if (!into[s.technology] || s.period > into[s.technology].period) into[s.technology] = s;
  }
  const total = TECHS.reduce((t, k) => t + (market[k]?.value || 0), 0);
  const rows = d.operators.map((o) => {
    const parts = TECHS.map((k) => latest[o.id]?.[k]).filter(Boolean);
    return { id: o.id, name: o.name, parts, sum: parts.reduce((t, p) => t + (p.value || 0), 0) };
  });
  const rest = TECHS.map((k) => {
    const named = rows.reduce((t, r) => t + (r.parts.find((p) => p.technology === k)?.value || 0), 0);
    return market[k] && { technology: k, value: Math.max(0, market[k].value - named), period: market[k].period, confidence: 'Confirmed', product: 'Everyone else', source_name: market[k].source_name, source_url: market[k].source_url };
  }).filter((x) => x && x.value > 0);
  rows.push({ id: 'rest', name: 'All other operators', parts: rest, sum: rest.reduce((t, p) => t + p.value, 0) });
  const known = rows.filter((r) => r.sum).sort((a, b) => (a.id === 'rest') - (b.id === 'rest') || b.sum - a.sum);
  const unknown = rows.filter((r) => !r.sum);

  // Growth: latest fibre reading against the one before it, only where both months are shared by the leaders.
  const series = {};
  for (const s of d.subscribers) if (s.technology === 'FTTH' && s.value && s.operator_id !== 'market') (series[s.operator_id] ??= []).push(s);
  const growth = Object.entries(series).map(([id, a]) => {
    a.sort((x, y) => x.period.localeCompare(y.period));
    const [p, q] = a.slice(-2);
    return q && { id, name: name[id], from: p.period, to: q.period, rate: q.value / p.value - 1, added: q.value - p.value };
  }).filter(Boolean).sort((a, b) => b.rate - a.rate);
  const newest = growth.reduce((m, g) => g.to > m ? g.to : m, '');
  return { name, market, total, known, unknown, growth: growth.filter((g) => g.to === newest) };
}

const withTax = (p, d) => p.tax_included ? p.price_pkr : p.price_pkr * d.tax.multiplier;

// ---------------------------------------------------------------- pieces

function Kpi({ label, value, note }) {
  return <div className="border-t border-line py-4 sm:border-t-0 sm:border-l sm:px-5 sm:first:border-l-0 sm:first:pl-0">
    <p className="text-[15px] text-soft">{label}</p>
    <p className="font-head text-[34px] font-semibold leading-tight tabular-nums">{value}</p>
    <p className="text-sm text-soft">{note}</p>
  </div>;
}

function Seg({ label, options, value, onChange }) {
  return <div role="group" aria-label={label} className="inline-flex overflow-hidden rounded border border-line">
    {options.map(([k, t]) => <button key={k} type="button" aria-pressed={value === k} onClick={() => onChange(k)}
      className={`seg ${value === k ? 'bg-brand text-onbrand' : 'bg-bg text-ink hover:bg-zone'}`}>{t}</button>)}
  </div>;
}

function Tag({ kind }) {
  return <span className={`inline-block whitespace-nowrap rounded border px-1.5 text-[13px] ${kind === 'Confirmed' ? 'border-good text-good' : 'border-dashed border-soft text-soft'}`}>{kind}</span>;
}

function Share({ a }) {
  const [mode, setMode] = useState('count');
  const [on, setOn] = useState(TECHS);
  const [pick, setPick] = useState(null);
  const shown = a.known.map((r) => ({ ...r, parts: r.parts.filter((p) => p.value && on.includes(p.technology)) }))
    .map((r) => ({ ...r, sum: r.parts.reduce((t, p) => t + p.value, 0) })).filter((r) => r.sum)
    .sort((x, y) => (x.id === 'rest') - (y.id === 'rest') || y.sum - x.sum);
  const max = Math.max(1, ...shown.map((r) => r.sum));
  const base = shown.reduce((t, r) => t + r.sum, 0) || 1;
  const cur = shown.flatMap((r) => r.parts.map((p) => ({ r, p }))).find((x) => pick === x.r.id + x.p.technology);
  return <section id="share" className="wrap py-10">
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div><h2 className="text-[28px] leading-tight">Subscribers by operator and product</h2>
        <p className="max-w-[65ch] text-soft">Select a bar to see its product, month and source. Hatched bars are estimates.</p></div>
      <Seg label="Show" value={mode} onChange={setMode} options={[['count', 'Subscribers'], ['share', 'Market share']]} />
    </div>
    <div className="mt-4 flex flex-wrap gap-2">{TECHS.map((k) => <button key={k} type="button" aria-pressed={on.includes(k)}
      onClick={() => setOn(on.includes(k) ? on.filter((x) => x !== k) : [...on, k])}
      className={`flex h-11 items-center gap-2 rounded border border-line px-3 text-[15px] ${on.includes(k) ? '' : 'text-soft line-through'}`}>
      <i className={`h-3.5 w-3.5 rounded-sm ${on.includes(k) ? TECH_BG[k] : 'bg-line'}`} />{TECH_NAME[k]}</button>)}</div>
    <div className="mt-5 grid gap-2.5">{shown.map((r) => <div key={r.id} className="grid grid-cols-[104px_minmax(0,1fr)_64px] items-center gap-3 sm:grid-cols-[200px_minmax(0,1fr)_80px]">
      <span className="text-[15px] leading-tight">{r.name}</span>
      <span className="flex h-8 gap-px">{r.parts.map((p) => { const id = r.id + p.technology; return <button key={id} type="button" aria-pressed={pick === id}
        aria-label={`${r.name}, ${TECH_NAME[p.technology]}: ${n(p.value)}`} onClick={() => setPick(pick === id ? null : id)} onMouseEnter={() => setPick(id)}
        style={{ width: `${100 * p.value / max}%`, minWidth: 3, ...(p.confidence === 'Estimated' ? { backgroundImage: 'repeating-linear-gradient(135deg,transparent 0 5px,var(--bg) 5px 7px)' } : {}) }}
        className={`${TECH_BG[p.technology]} ${pick && pick !== id ? 'opacity-50' : ''}`} />; })}</span>
      <span className="text-right font-medium tabular-nums">{mode === 'count' ? short(r.sum) : pct(r.sum / base)}</span>
    </div>)}
    {!shown.length && <p className="py-6 text-soft">Turn on at least one technology to see the chart.</p>}</div>
    <div className="mt-4 min-h-[76px] rounded bg-zone p-4 text-[15px]" aria-live="polite">{cur
      ? <><b>{cur.r.name}, {cur.p.product}</b>: {n(cur.p.value)} {TECH_NAME[cur.p.technology]} lines in {month(cur.p.period)}, {pct(cur.p.value / a.market[cur.p.technology].value)} of all {TECH_NAME[cur.p.technology]} lines. <Tag kind={cur.p.confidence} /> <Src url={cur.p.source_url}>{cur.p.source_name}</Src>.{cur.p.note ? ` ${cur.p.note}.` : ''}</>
      : <>No public count for {a.unknown.map((r) => r.name).join(', ')}, so they are part of "All other operators". Enterprise lines from Cybernet are counted under StormFiber.</>}</div>
  </section>;
}

function Growth({ a, d }) {
  if (a.growth.length < 2) return null;
  const max = Math.max(...a.growth.map((g) => Math.abs(g.added)));
  const m = d.subscribers.filter((s) => s.operator_id === 'market' && s.technology === 'FTTH').sort((x, y) => x.period.localeCompare(y.period));
  const [p, q] = m.slice(-2);
  const jump = p && q && q.value / p.value - 1 > 0.15;
  return <section id="growth" className="bg-zone"><div className="wrap grid gap-8 py-10 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
    <div><h2 className="text-[28px] leading-tight">Fibre lines added</h2><p className="text-soft">{month(a.growth[0].from)} to {month(a.growth[0].to)}, operators with both readings</p>
      <div className="mt-4 grid gap-2.5">{[...a.growth].sort((x, y) => y.added - x.added).map((g) => <div key={g.id} className="grid grid-cols-[104px_minmax(0,1fr)_112px] items-center gap-3 text-[15px] sm:grid-cols-[200px_minmax(0,1fr)_120px]">
        <span className="leading-tight">{g.name}</span><span className="h-6"><i className={`block h-full ${g.added < 0 ? 'bg-bad' : 'bg-ftth'}`} style={{ width: `${100 * Math.abs(g.added) / max}%` }} /></span>
        <span className="text-right tabular-nums"><b className="font-medium">{g.added < 0 ? '−' : '+'}{short(Math.abs(g.added))}</b> <span className="text-soft">{pct(g.rate, 0)}</span></span></div>)}</div></div>
    {jump && <div className="self-center"><h3 className="text-xl">Treat the latest share figures with care</h3>
      <p className="mt-2 max-w-[60ch]">The reported fibre total went from {short(p.value)} in {month(p.period)} to {short(q.value)} in {month(q.period)}. The named operators added only {short(a.growth.reduce((t, g) => t + g.added, 0))} between them since {month(a.growth[0].from)}, too few to explain that. A likely reason is that more small providers were counted, which lowers every operator's share without anyone losing customers. Confirm this with PTA.</p></div>}
  </div></section>;
}

const START = { city: '', tier: 'all', op: '', tech: '', sort: 'value', tax: 'est', q: '' };

function Offers({ d, a }) {
  const [f, set] = useSaved('pkbb-filters', START);
  // Opens on the 100 Mbps plan of the four main operators that sell one.
  const [picked, setPicked] = useState(() => ['ptcl', 'stormfiber', 'transworld', 'optix'].map((o) => `${o}-ftth-100`).filter((id) => d.packages.some((p) => p.id === id && p.active)));
  const [all, setAll] = useState(false);
  const price = (p) => f.tax === 'est' ? withTax(p, d) : p.price_pkr;
  const tier = TIERS.find((t) => t[0] === f.tier) || TIERS[0];
  const cities = [...new Set(d.operators.flatMap((o) => o.cities))].sort();
  const opById = Object.fromEntries(d.operators.map((o) => [o.id, o]));
  const rows = useMemo(() => d.packages.filter((p) => p.active && (!f.city || opById[p.operator_id].cities.includes(f.city)) && (!f.op || p.operator_id === f.op) && (!f.tech || p.technology === f.tech)
    && p.download_mbps >= tier[2] && p.download_mbps < tier[3] && (!f.q || [p.name, p.vas, p.promo].join(' ').toLowerCase().includes(f.q.toLowerCase())))
    .map((p) => ({ ...p, shown: price(p), per: price(p) / p.download_mbps }))
    .sort((x, y) => f.sort === 'price' ? x.shown - y.shown : f.sort === 'speed' ? y.download_mbps - x.download_mbps || x.shown - y.shown : x.per - y.per), [f, d]);
  const best = Math.min(...rows.map((r) => r.per));
  const view = all ? rows : rows.slice(0, 12);
  const cmp = picked.map((id) => d.packages.find((p) => p.id === id)).filter(Boolean).map((p) => ({ ...p, shown: price(p), per: price(p) / p.download_mbps }));
  const toggle = (id) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id].slice(-4));
  const Sel = ({ id, label, k, children }) => <label className="grid gap-1 text-sm text-soft" htmlFor={id}>{label}<select id={id} className="field" value={f[k]} onChange={(e) => { set({ [k]: e.target.value }); setAll(false); }}>{children}</select></label>;
  const ROWS = [['Operator', (p) => a.name[p.operator_id]], ['Technology', (p) => TECH_NAME[p.technology]], ['Download', (p) => `${p.download_mbps} Mbps`], ['Upload', (p) => p.upload_mbps ? `${p.upload_mbps} Mbps` : 'Not published'],
    [f.tax === 'est' ? 'Monthly, with tax' : 'Monthly, as advertised', (p) => `Rs ${n(p.shown)}${f.tax === 'est' && !p.tax_included ? ' (est.)' : ''}`], ['Rs per Mbps', (p) => p.per.toFixed(1)],
    ['Installation', (p) => p.install_pkr ? `Rs ${n(p.install_pkr)}${p.install_note ? `, ${p.install_note}` : ''}` : p.install_note || 'Not published'], ['Included extras', (p) => p.vas || 'None listed'], ['Data limit', (p) => p.data_cap || 'Not stated'], ['Promotion', (p) => p.promo || 'None listed'],
    ['Source', (p) => <><Src url={p.source_url}>{p.source_name}</Src>, {day(p.source_date)}</>]];
  return <section id="offers" className="wrap py-10">
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div><h2 className="text-[28px] leading-tight">Compare offers</h2><p className="max-w-[65ch] text-soft">Tick up to four offers to see them side by side. City shows operators present there; street-level coverage varies.</p></div>
      <Seg label="Price shown" value={f.tax} onChange={(v) => set({ tax: v })} options={[['est', 'With tax'], ['raw', 'As advertised']]} />
    </div>
    <div className="mt-5 grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {Sel({ id: 'f-city', label: 'City', k: 'city', children: [<option key="" value="">All cities</option>, ...cities.map((c) => <option key={c}>{c}</option>)] })}
      {Sel({ id: 'f-tier', label: 'Speed', k: 'tier', children: TIERS.map(([k, t]) => <option key={k} value={k}>{t}</option>) })}
      {Sel({ id: 'f-op', label: 'Operator', k: 'op', children: [<option key="" value="">All operators</option>, ...d.operators.filter((o) => d.packages.some((p) => p.operator_id === o.id)).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)] })}
      {Sel({ id: 'f-tech', label: 'Technology', k: 'tech', children: [<option key="" value="">All</option>, ...TECHS.map((t) => <option key={t} value={t}>{TECH_NAME[t]}</option>)] })}
      {Sel({ id: 'f-sort', label: 'Sort by', k: 'sort', children: [['value', 'Best value'], ['price', 'Lowest price'], ['speed', 'Highest speed']].map(([k, t]) => <option key={k} value={k}>{t}</option>) })}
      <label className="grid gap-1 text-sm text-soft" htmlFor="f-q">Search<input id="f-q" className="field" type="search" placeholder="TV, free, 100" value={f.q} onChange={(e) => set({ q: e.target.value })} /></label>
    </div>
    {cmp.length > 0 && <div className="panel mt-5 overflow-hidden"><div className="flex items-center justify-between gap-3 bg-brand px-4 py-2 text-onbrand"><h3 className="text-lg">Side by side</h3><button type="button" className="h-11 underline" onClick={() => setPicked([])}>Clear</button></div>
      <div className="overflow-x-auto"><table className="w-full text-left text-[15px]" style={{ minWidth: 150 + 170 * cmp.length }}><thead><tr><th className="w-36 p-3" />{cmp.map((p) => <th key={p.id} className="p-3 align-top font-semibold">{p.name}</th>)}</tr></thead>
        <tbody>{ROWS.map(([l, g]) => <tr key={l} className="border-t border-line"><th className="p-3 align-top font-normal text-soft">{l}</th>{cmp.map((p) => <td key={p.id} className={`p-3 align-top ${l === 'Rs per Mbps' && cmp.length > 1 && p.per === Math.min(...cmp.map((x) => x.per)) ? 'font-semibold text-good' : ''}`}>{g(p)}</td>)}</tr>)}</tbody></table></div></div>}
    <div className="mt-5 hidden md:block"><table className="w-full text-left text-[15px]"><thead className="text-sm text-soft"><tr className="border-b border-line">
      <th className="w-10 py-2"><span className="sr-only">Compare</span></th><th className="py-2 pr-3 font-medium">Offer</th><th className="py-2 pr-3 text-right font-medium">Mbps</th><th className="py-2 pr-3 text-right font-medium">Rs a month</th><th className="py-2 pr-3 text-right font-medium">Rs per Mbps</th><th className="py-2 pr-3 font-medium">Extras and promotions</th><th className="py-2 font-medium">Data quality</th></tr></thead>
      <tbody>{view.map((p) => <tr key={p.id} className="border-b border-line align-top"><td className="py-3"><input type="checkbox" className="h-5 w-5 accent-[var(--ftth)]" aria-label={`Compare ${p.name}`} checked={picked.includes(p.id)} onChange={() => toggle(p.id)} /></td>
        <td className="py-3 pr-3"><b className="font-medium">{p.name}</b><br /><span className="flex items-center gap-1.5 text-sm text-soft"><i className={`h-2.5 w-2.5 rounded-sm ${TECH_BG[p.technology]}`} />{TECH_NAME[p.technology]}{p.data_cap ? `, ${p.data_cap}` : ''}</span></td>
        <td className="py-3 pr-3 text-right tabular-nums">{p.download_mbps}</td><td className="py-3 pr-3 text-right tabular-nums">{n(p.shown)}{f.tax === 'est' && !p.tax_included && <span className="block text-[13px] text-soft">est. from {n(p.price_pkr)}</span>}{f.tax === 'raw' && <span className="block text-[13px] text-soft">{p.tax_included ? 'incl. tax' : '+ tax'}</span>}</td>
        <td className={`py-3 pr-3 text-right font-medium tabular-nums ${p.per === best ? 'text-good' : ''}`}>{p.per.toFixed(1)}</td><td className="max-w-[300px] py-3 pr-3 text-sm">{[p.vas, p.promo].filter(Boolean).join('. ') || <span className="text-soft">None listed</span>}</td>
        <td className="py-3 text-sm"><Tag kind={p.confidence} /><br /><Src url={p.source_url}>{day(p.source_date)}</Src></td></tr>)}</tbody></table></div>
    <div className="mt-5 grid gap-3 md:hidden">{view.map((p) => <label key={p.id} className="panel grid grid-cols-[24px_minmax(0,1fr)_auto] gap-x-3 p-3 text-[15px]"><input type="checkbox" className="mt-1 h-5 w-5 accent-[var(--ftth)]" checked={picked.includes(p.id)} onChange={() => toggle(p.id)} />
      <span><b className="font-medium">{p.name}</b><span className="block text-sm text-soft">{p.download_mbps} Mbps, {TECH_NAME[p.technology]}{p.data_cap ? `, ${p.data_cap}` : ''}</span>{(p.vas || p.promo) && <span className="block text-sm">{[p.vas, p.promo].filter(Boolean).join('. ')}</span>}<span className="mt-1 block text-sm"><Tag kind={p.confidence} /> <Src url={p.source_url}>{day(p.source_date)}</Src></span></span>
      <span className="text-right tabular-nums"><b className="font-medium">Rs {n(p.shown)}</b><span className={`block text-sm ${p.per === best ? 'font-medium text-good' : 'text-soft'}`}>{p.per.toFixed(1)} per Mbps</span></span></label>)}</div>
    {!rows.length && <p className="py-8 text-soft">No offers match these filters. <button type="button" className="h-11 underline" onClick={() => set(START)}>Clear filters</button></p>}
    {rows.length > 12 && <button type="button" className="mt-4 h-11 rounded border border-line px-4 font-medium hover:bg-zone" onClick={() => setAll(!all)}>{all ? 'Show the best 12' : `Show all ${rows.length} offers`}</button>}
    <p className="mt-4 max-w-[80ch] text-sm text-soft">"With tax" multiplies prices advertised without tax by {d.tax.multiplier}: {d.tax.note} PTCL Flash Fiber and Optix already advertise with tax.</p>
  </section>;
}

const KIND = { price_drop: ['Price drop', 'text-good'], price_rise: ['Price rise', 'text-bad'], speed_upgrade: ['Speed upgrade', 'text-good'], promo: ['Promotion', 'text-ftth'], new_offer: ['New offer', 'text-ftth'], withdrawn: ['Withdrawn', 'text-soft'], price_check: ['Check needed', 'text-bad'] };

function Changes({ d, a }) {
  const [kind, setKind] = useState('');
  const list = d.changes.filter((c) => !kind || c.type === kind).sort((x, y) => y.date.localeCompare(x.date));
  const val = (c, v) => v == null || v === '' ? null : typeof v === 'number' ? (c.type === 'speed_upgrade' ? `${v} Mbps` : `Rs ${n(v)}`) : v;
  return <section id="changes" className="bg-zone"><div className="wrap py-10"><div className="flex flex-wrap items-end justify-between gap-4"><div><h2 className="text-[28px] leading-tight">Change log</h2>
    <p className="max-w-[65ch] text-soft">{d.tracking_since ? `Tracked daily since ${day(d.tracking_since)}. Entries marked "background" were researched by hand.` : 'Daily tracking has not started yet. The entries below are background, researched by hand.'}</p></div>
    <label className="grid gap-1 text-sm text-soft" htmlFor="c-kind">Type<select id="c-kind" className="field" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All changes</option>{[...new Set(d.changes.map((c) => c.type))].map((k) => <option key={k} value={k}>{(KIND[k] || [k])[0]}</option>)}</select></label></div>
    <ol className="mt-5">{list.slice(0, 40).map((c) => { const [t, cls] = KIND[c.type] || [c.type, '']; const o = val(c, c.old_value), w = val(c, c.new_value); return <li key={c.id} className="grid gap-x-4 border-t border-line py-3 text-[15px] sm:grid-cols-[110px_130px_minmax(0,1fr)_auto]">
      <span className="text-soft">{day(c.date)}</span><span className={`font-medium ${cls}`}>{t}</span><span>{c.title}{c.status === 'review' && <b className="font-medium text-bad"> Not applied, needs review.</b>}{c.origin === 'baseline' && <span className="text-soft"> (background)</span>}</span>
      <span className="tabular-nums">{o && w ? `${o} → ${w} ` : ''}{safe(c.source_url) && <Src url={c.source_url}>source</Src>}</span></li>; })}</ol></div></section>;
}

const STATUS = { ok: ['Read from operator', 'text-good'], fallback: ['Read from listing site', 'text-ftth'], failed: ['Last run failed', 'text-bad'], baseline: ['Baseline research', 'text-soft'] };

function Fresh({ d }) {
  return <section id="sources" className="wrap py-10"><h2 className="text-[28px] leading-tight">How fresh is each source?</h2><p className="max-w-[65ch] text-soft">When a source fails, its last known offers stay on the page with their old date.</p>
    <div className="mt-5 grid gap-x-8 md:grid-cols-2">{d.operators.map((o) => { const [t, c] = STATUS[o.scrape.status] || STATUS.baseline; const own = d.packages.filter((p) => p.operator_id === o.id && p.active); const est = own.filter((p) => p.confidence === 'Estimated').length;
      return <div key={o.id} className="border-t border-line py-3 text-[15px]"><div className="flex flex-wrap justify-between gap-x-3"><b className="font-medium"><Src url={o.website}>{o.name}</Src></b><span className={c}>{t}</span></div>
        <p className="text-soft">{own.length ? `${own.length} offers, ${est} estimated.` : 'No public prices.'} {o.coverage_note}.{o.scrape.status === 'failed' ? ` ${o.scrape.message}` : ''}</p></div>; })}
      <div className="border-t border-line py-3 text-[15px]"><div className="flex flex-wrap justify-between gap-x-3"><b className="font-medium">PTA subscriber figures</b><span className={(STATUS[d.pta?.status] || STATUS.baseline)[1]}>{(STATUS[d.pta?.status] || STATUS.baseline)[0].replace('operator', 'PTA')}</span></div><p className="text-soft">Published monthly. {d.pta?.message}.</p></div></div></section>;
}

function App({ d }) {
  const a = useMemo(() => analyse(d), [d]);
  const nowMs = Date.now(), age = Math.max(0, (nowMs - Date.parse(d.last_updated)) / 864e5);
  const lead = a.known.filter((r) => r.id !== 'rest').map((r) => ({ name: r.name, v: r.parts.find((p) => p.technology === 'FTTH')?.value || 0 })).sort((x, y) => y.v - x.v);
  const adder = [...a.growth].sort((x, y) => y.added - x.added)[0];
  const fibre = d.packages.filter((p) => p.active && p.technology === 'FTTH' && p.download_mbps >= 20 && !/-tv\d*$/.test(p.id)).map((p) => withTax(p, d) / p.download_mbps).sort((x, y) => x - y);
  const avg = fibre.reduce((t, x) => t + x, 0) / (fibre.length || 1);
  const recent = d.changes.filter((c) => c.origin === 'tracker' && nowMs - Date.parse(c.date + 'T00:00:00+05:00') < 7 * 864e5);
  const est = d.packages.filter((p) => p.active && p.confidence === 'Estimated').length, live = d.packages.filter((p) => p.active).length;
  const [g1, g2] = a.growth;
  return <>
    <header className="bg-brand text-onbrand"><div className="wrap py-8">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 text-[15px]"><p className="font-medium">Pakistan broadband tracker</p>
        <p role="status">{d.tracking_since ? `Updated ${clock(d.last_updated)}` : `Baseline of ${clock(d.last_updated)}`}{age > 2 ? `. ${Math.floor(age)} days old, check the daily run` : ''}</p></div>
      <h1 className="mt-6 max-w-[24ch] text-[34px] leading-[1.06] sm:text-[48px]">{lead[0].name} holds {pct(lead[0].v / a.market.FTTH.value)} of fibre{adder ? (adder.name === lead[0].name ? ' and is adding more lines than any tracked rival' : `, but ${adder.name} is adding more lines`) : ''}</h1>
      <p className="mt-3 max-w-[65ch]">{lead[1].name} is second with {pct(lead[1].v / a.market.FTTH.value)}. {est} of the {live} offers below are estimates or come from a third-party listing.</p>
    </div></header>
    <nav aria-label="Sections" className="border-b border-line"><div className="wrap flex gap-5 overflow-x-auto">{[['share', 'Subscribers'], ['growth', 'Growth'], ['offers', 'Offers'], ['changes', 'Change log'], ['sources', 'Sources']].map(([k, t]) => <a key={k} href={`#${k}`} className="flex h-11 flex-none items-center no-underline hover:underline">{t}</a>)}</div></nav>
    <section aria-label="Key figures" className="wrap grid py-4 sm:grid-cols-2 lg:grid-cols-4">
      <Kpi label="Fixed broadband lines" value={short(a.total)} note={`${month(a.market.FTTH.period)}, ${pct(a.market.FTTH.value / a.total, 0)} on fibre`} />
      <Kpi label="Fastest-growing operator" value={g1 ? g1.name.split(' ')[0] : 'Not known yet'} note={g1 ? `+${pct(g1.rate, 0)} fibre lines, ${month(g1.from)} to ${month(g1.to)}${g2 ? `. Next: ${g2.name.split(' ')[0]}, +${pct(g2.rate, 0)}` : ''}` : 'Needs two PTA readings'} />
      <Kpi label="Average fibre price per Mbps" value={`Rs ${n(avg)}`} note={`With tax, ${fibre.length} internet-only plans of 20 Mbps or more. Half cost under Rs ${n(fibre[Math.floor(fibre.length / 2)] || 0)}`} />
      <Kpi label="Offer changes, last 7 days" value={d.tracking_since ? recent.length : 'Not started'} note={d.tracking_since ? `${recent.filter((c) => c.type === 'price_drop').length} price drops, ${recent.filter((c) => c.status === 'review').length} to review` : 'Counts begin with your first daily run'} />
    </section>
    <main><Share a={a} /><Growth a={a} d={d} /><Offers d={d} a={a} /><Changes d={d} a={a} /><Fresh d={d} /></main>
    <footer className="wrap border-t border-line py-6 text-sm text-soft">Built from public sources. Not an official publication of PTA or any operator.</footer>
  </>;
}

const root = ReactDOM.createRoot(document.getElementById('root'));
fetch('data.json?t=' + Math.floor(Date.now() / 6e5), { cache: 'no-cache' }).catch(() => fetch('data.json'))
  .then((r) => r.ok ? r : fetch('data.json')).then((r) => { if (!r.ok) throw new Error(`data.json: ${r.status}`); return r.json(); })
  .then((d) => root.render(<App d={d} />))
  .catch((e) => root.render(<div className="wrap py-10"><h1 className="text-3xl">The data file could not be loaded</h1><p>{String(e.message)}. If you opened this file directly, run "python3 -m http.server -d site" and open http://localhost:8000.</p></div>));
}
